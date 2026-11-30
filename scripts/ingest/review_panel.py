"""Interactive Visual Human Review Panel for RemedIA complementary sources (C01-C17).

Generates a self-contained Split-View HTML/CSS/JS review UI (`painel-revisao.html`),
a flat review queue (`fila-revisao.csv`), and a signed decision ledger (`decisoes-revisao.json`).
Can also run a local stdlib HTTP server (`--serve --port 8765`) so human approvals, text
corrections, suspensions, and exclusions made in the browser are persisted directly to disk.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import threading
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
from scripts.ingest.build_complementary_silver import (
    MANIFEST_PATH,
    ROOT,
    SILVER_DIR,
    build_silver_layer,
)

CURATION_DIR = SILVER_DIR
DECISIONS_PATH = CURATION_DIR / "decisoes-revisao.json"
DRIFT_REPORT_PATH = CURATION_DIR / "drift_report.json"
PANEL_HTML_PATH = CURATION_DIR / "painel-revisao.html"
QUEUE_CSV_PATH = CURATION_DIR / "fila-revisao.csv"
PARENT_PATH = CURATION_DIR / "parent_sections.jsonl"
CHILD_PATH = CURATION_DIR / "child_chunks.jsonl"
REPORT_PATH = CURATION_DIR / "token_cleaning_report.json"


def sha256_str(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_decisions_ledger(
    parents: list[dict[str, Any]],
    decisions_path: Path = DECISIONS_PATH,
) -> dict[str, Any]:
    """Ensure every parent section has an entry in `decisoes-revisao.json`."""
    existing = load_json(decisions_path, {"project": "RemedIA", "decisions": {}})
    decisions_map: dict[str, dict[str, Any]] = existing.get("decisions", {})
    if isinstance(existing, list):
        decisions_map = {
            str(item["section_id"]): item for item in existing if "section_id" in item
        }

    updated_map: dict[str, dict[str, Any]] = {}
    for parent in parents:
        sec_id = str(parent["section_id"])
        sec_heading = parent.get("section_heading") or parent.get("section_title") or ""
        rec_decision = (
            parent.get("recommended_decision")
            or parent.get("recommended_status")
            or "approved"
        )
        prev = decisions_map.get(sec_id, {})
        prev_sha = prev.get("section_sha256")
        prev_src_sha = prev.get("source_text_sha256")
        is_same_hash = (
            prev_sha == parent["section_sha256"]
            and prev_src_sha == parent["source_text_sha256"]
        )
        if prev and is_same_hash:
            updated_map[sec_id] = prev
        else:
            updated_map[sec_id] = {
                "section_id": sec_id,
                "source_id": parent["source_id"],
                "title": parent["title"],
                "section_heading": sec_heading,
                "decision": parent["review_status"],
                "recommended_decision": rec_decision,
                "audit_alert": parent.get("audit_alert", ""),
                "reviewer": parent.get("reviewer"),
                "reviewed_at_utc": parent.get("reviewed_at_utc"),
                "rationale": parent.get("rationale"),
                "section_sha256": parent["section_sha256"],
                "source_text_sha256": parent["source_text_sha256"],
                "edited_text": None,
                "escopo": parent["escopo"],
                "instituicao": parent["instituicao"],
                "canal_servico": parent["canal_servico"],
                "territory": parent.get("territory", "DF"),
                "vigente": parent.get("vigente", True),
            }

    payload = {
        "project": "RemedIA",
        "corpus": "fontes-complementares-c01-c17",
        "updated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decisions": updated_map,
    }
    decisions_path.parent.mkdir(parents=True, exist_ok=True)
    decisions_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


def export_review_queue_csv(
    parents: list[dict[str, Any]],
    children: list[dict[str, Any]],
    decisions_payload: dict[str, Any],
    csv_path: Path = QUEUE_CSV_PATH,
) -> None:
    """Export flat review queue CSV for spreadsheet/audit inspection."""
    decisions_map = decisions_payload.get("decisions", {})
    child_counts: dict[str, int] = {}
    for ch in children:
        pid = str(ch.get("parent_section_id", ""))
        child_counts[pid] = child_counts.get(pid, 0) + 1

    fieldnames = [
        "section_id",
        "source_id",
        "title",
        "section_heading",
        "escopo",
        "instituicao",
        "canal_servico",
        "territory",
        "decision",
        "recommended_decision",
        "reviewer",
        "reviewed_at_utc",
        "rationale",
        "audit_alert",
        "child_count",
        "char_count",
        "section_sha256",
        "source_text_sha256",
        "source_url",
    ]
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for parent in parents:
            sec_id = str(parent["section_id"])
            dec = decisions_map.get(sec_id, {})
            sec_heading = parent.get("section_heading") or parent.get("section_title") or ""
            rec_dec = (
                parent.get("recommended_decision")
                or parent.get("recommended_status")
                or "approved"
            )
            writer.writerow(
                {
                    "section_id": sec_id,
                    "source_id": parent["source_id"],
                    "title": parent["title"],
                    "section_heading": sec_heading,
                    "escopo": dec.get("escopo", parent["escopo"]),
                    "instituicao": dec.get("instituicao", parent["instituicao"]),
                    "canal_servico": dec.get("canal_servico", parent["canal_servico"]),
                    "territory": dec.get("territory", parent.get("territory", "DF")),
                    "decision": dec.get("decision", parent["review_status"]),
                    "recommended_decision": rec_dec,
                    "reviewer": dec.get("reviewer") or "",
                    "reviewed_at_utc": dec.get("reviewed_at_utc") or "",
                    "rationale": dec.get("rationale") or "",
                    "audit_alert": parent.get("audit_alert") or "",
                    "child_count": child_counts.get(sec_id, 0),
                    "char_count": len(parent.get("text", "")),
                    "section_sha256": dec.get("section_sha256", parent["section_sha256"]),
                    "source_text_sha256": parent["source_text_sha256"],
                    "source_url": parent["source_url"],
                }
            )


def render_review_panel_html(
    parents: list[dict[str, Any]],
    children: list[dict[str, Any]],
    cleaning_report: dict[str, Any],
    drift_report: dict[str, Any],
    decisions_payload: dict[str, Any],
) -> str:
    """Render self-contained Split-View interactive review panel HTML."""
    embedded_state = {
        "project": "RemedIA",
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parents": parents,
        "children": children,
        "cleaning_report": cleaning_report,
        "drift_report": drift_report,
        "decisions_payload": decisions_payload,
    }
    state_json = json.dumps(embedded_state, ensure_ascii=False).replace("</", "<\\/")

    template = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
__THEME_HEAD__
  <title>RemedIA — Painel Visual de Validação Humana (Fontes Complementares C01–C17)</title>
  <style>
__THEME_CSS__
    body {
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 12px 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .brand {
      display: flex;
      align-items: baseline;
      gap: 10px;
      flex-wrap: wrap;
    }
    .brand-tag {
      font-family: var(--mono);
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }
    .brand h1 {
      font-size: 16px;
      margin: 0;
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
      flex-wrap: wrap;
      gap: 6px 14px;
      font-size: 12px;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
    }
    .kpi-item {
      display: inline-flex;
      align-items: baseline;
      gap: 4px;
    }
    .kpi-item strong {
      color: var(--ink);
      font-weight: 600;
      font-family: var(--mono);
    }
    .kpi-item.kpi-pending strong { color: var(--pending); }
    .kpi-item.kpi-ok strong { color: var(--ok); }
    .kpi-item.kpi-accent strong { color: var(--accent); }
    .kpi-item.kpi-warn strong { color: var(--warn); }
    .kpi-item.kpi-danger strong { color: var(--danger); }

    .toolbar {
      background: var(--bg);
      border-bottom: 1px solid var(--border);
      padding: 8px 20px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: space-between;
    }
    .filters {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    input, select, textarea, button {
      font-family: inherit;
      font-size: 12.5px;
    }
    input[type="text"], select {
      background: var(--surface);
      color: var(--ink);
      border: 1px solid var(--control-border);
      padding: 5px 9px;
      border-radius: 6px;
    }
    button {
      cursor: pointer;
      border: 1px solid var(--control-border);
      background: var(--surface);
      color: var(--ink);
      padding: 5px 11px;
      border-radius: 6px;
      font-weight: 500;
      transition: background-color 0.12s ease, border-color 0.12s ease;
    }
    button:hover {
      background: var(--surface-subtle);
    }
    .btn-ghost {
      background: transparent;
      color: var(--muted);
    }
    .btn-ghost:hover {
      color: var(--ink);
    }
    .btn-primary {
      border-color: var(--accent);
      color: var(--accent);
      background: var(--accent-soft);
    }
    .btn-primary:hover {
      background: var(--surface-subtle);
    }
    .btn-approve { border-color: var(--ok); color: var(--ok); }
    .btn-approve:hover { background: var(--ok-soft); }
    .btn-correct { border-color: var(--accent); color: var(--accent); }
    .btn-correct:hover { background: var(--accent-soft); }
    .btn-suspend { border-color: var(--warn); color: var(--warn); }
    .btn-suspend:hover { background: var(--warn-soft); }
    .btn-reject { border-color: var(--danger); color: var(--danger); }
    .btn-reject:hover { background: var(--danger-soft); }

    .workspace {
      display: grid;
      grid-template-columns: 272px 1fr 1.15fr;
      flex: 1;
      min-height: 0;
      overflow: hidden;
    }
    .sidebar {
      border-right: 1px solid var(--border);
      background: var(--surface);
      overflow-y: auto;
      display: flex;
      flex-direction: column;
    }
    .section-item {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      border-left: 2px solid transparent;
      cursor: pointer;
    }
    .section-item:hover {
      background: var(--surface-subtle);
    }
    .section-item.active {
      background: var(--surface-subtle);
      border-left-color: var(--accent);
    }
    .sec-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      margin-bottom: 3px;
    }
    .sec-id {
      font-family: var(--mono);
      font-size: 11.5px;
      font-weight: 600;
      color: var(--ink);
    }
    .tag-alert {
      font-size: 10px;
      font-weight: 600;
      text-transform: uppercase;
      color: var(--warn);
      margin-left: 4px;
    }
    .badge {
      font-size: 10px;
      font-weight: 600;
      font-family: var(--mono);
      padding: 1px 7px;
      border-radius: 999px;
      text-transform: uppercase;
      border: 1px solid var(--border);
      color: var(--muted);
    }
    .badge-approved, .badge-corrected {
      color: var(--ok);
      background: var(--ok-soft);
      border-color: var(--ok);
    }
    .badge-pending {
      color: var(--pending);
      background: var(--pending-soft);
      border-color: var(--pending);
    }
    .badge-suspended {
      color: var(--warn);
      background: var(--warn-soft);
      border-color: var(--warn);
    }
    .badge-rejected {
      color: var(--danger);
      background: var(--danger-soft);
      border-color: var(--danger);
    }
    .sec-title {
      font-size: 12.5px;
      font-weight: 500;
      line-height: 1.35;
      margin-bottom: 3px;
    }
    .sec-meta {
      font-size: 11px;
      color: var(--muted);
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .pane {
      overflow-y: auto;
      padding: 16px 20px 28px;
      border-right: 1px solid var(--border);
    }
    .pane:last-child {
      border-right: none;
    }
    .pane-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 10px;
      margin-bottom: 14px;
    }
    .pane-title {
      font-size: 12px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }
    .provenance-row {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 6px 12px;
      font-size: 12px;
      margin-bottom: 10px;
    }
    .provenance-row a {
      word-break: break-all;
    }
    .meta-disclosure {
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 10px;
      margin-bottom: 14px;
      background: var(--surface);
      font-size: 11.5px;
    }
    .meta-disclosure summary {
      cursor: pointer;
      color: var(--muted);
      font-weight: 500;
    }
    .meta-disclosure-body {
      margin-top: 8px;
      display: grid;
      gap: 6px;
    }
    .meta-line {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: baseline;
    }
    .meta-line span {
      color: var(--muted);
      font-size: 11px;
      min-width: 110px;
    }
    .meta-line code, .mono {
      font-family: var(--mono);
      font-size: 11px;
      word-break: break-all;
    }
    .field-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 8px;
      margin-bottom: 12px;
    }
    .field-group label, .field-label {
      display: block;
      font-size: 11px;
      color: var(--muted);
      margin-bottom: 4px;
      font-weight: 500;
    }
    .field-group select, .field-group input {
      width: 100%;
    }
    .subhead {
      margin: 16px 0 6px;
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }
    .alert-banner {
      background: var(--warn-soft);
      border-left: 3px solid var(--warn);
      color: var(--ink);
      padding: 9px 12px;
      border-radius: 0 6px 6px 0;
      font-size: 12px;
      margin-bottom: 12px;
      line-height: 1.45;
    }
    .code-box {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px;
      font-family: var(--mono);
      font-size: 12px;
      line-height: 1.55;
      white-space: pre-wrap;
      word-break: break-word;
      max-height: 300px;
      overflow-y: auto;
    }
    textarea.editor {
      width: 100%;
      min-height: 200px;
      background: var(--surface);
      color: var(--ink);
      border: 1px solid var(--control-border);
      border-radius: 6px;
      padding: 12px;
      font-family: var(--mono);
      font-size: 12px;
      line-height: 1.6;
      resize: vertical;
    }
    .child-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px 12px;
      margin-bottom: 8px;
    }
    .child-header {
      font-family: var(--mono);
      font-size: 11px;
      color: var(--muted);
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 6px;
      display: block;
    }
    .child-body {
      font-size: 12px;
      line-height: 1.5;
      white-space: pre-wrap;
    }
    .decision-box {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px;
      margin-top: 12px;
    }
    .decision-inputs {
      display: grid;
      grid-template-columns: 1fr 2fr;
      gap: 8px;
    }
    .decision-actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-top: 10px;
    }
    .diff-removed {
      background: var(--danger-soft);
      color: var(--danger);
      text-decoration: line-through;
    }
    .status-toast {
      font-size: 12px;
      color: var(--ok);
      font-weight: 500;
    }
    .empty-note {
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px 12px;
      font-size: 12px;
      color: var(--warn);
      background: var(--warn-soft);
    }
    a {
      color: var(--accent);
      text-decoration: none;
    }
    a:hover {
      text-decoration: underline;
    }
    @media (max-width: 980px) {
      body {
        height: auto;
        overflow: auto;
      }
      .workspace {
        grid-template-columns: 1fr;
        overflow: visible;
      }
      .sidebar {
        max-height: 260px;
        border-right: none;
        border-bottom: 1px solid var(--border);
      }
      .pane {
        border-right: none;
        border-bottom: 1px solid var(--border);
      }
      .field-grid,
      .decision-inputs {
        grid-template-columns: 1fr;
      }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="brand-tag">RemedIA · HITL</span>
      <h1>Painel Visual de Validação Humana — Complementares (C01–C17)</h1>
    </div>
    <div class="header-right">
      <div class="kpi-strip" aria-label="Resumo da revisão">
        <span class="kpi-item"><strong id="kpiTotal">0</strong> seções</span>
        <span class="kpi-item kpi-pending"><strong id="kpiPending">0</strong> pendentes</span>
        <span class="kpi-item kpi-ok"><strong id="kpiApproved">0</strong> aprovadas</span>
        <span class="kpi-item kpi-accent"><strong id="kpiCorrected">0</strong> corrigidas</span>
        <span class="kpi-item kpi-warn"><strong id="kpiSuspended">0</strong> suspensas</span>
        <span class="kpi-item kpi-danger"><strong id="kpiRejected">0</strong> rejeitadas</span>
        <span class="kpi-item kpi-ok"><strong id="kpiTokenSave">0%</strong> tokens</span>
      </div>
      __THEME_TOGGLE__
    </div>
  </header>

  <div class="toolbar">
    <div class="filters">
      <input type="text" id="filterSearch" aria-label="Buscar seção" placeholder="Buscar seção, C01..C17 ou título..." style="width:220px" />
      <select id="filterSource" aria-label="Filtrar por fonte"><option value="">Todas as fontes</option></select>
      <select id="filterStatus" aria-label="Filtrar por status">
        <option value="">Todos os status</option>
        <option value="pending">Pendentes</option>
        <option value="approved">Aprovadas</option>
        <option value="corrected">Corrigidas</option>
        <option value="suspended">Suspensas</option>
        <option value="rejected">Rejeitadas</option>
      </select>
      <select id="filterAlert" aria-label="Filtrar por alerta">
        <option value="">Com ou sem alerta</option>
        <option value="with_alert">Com alerta de auditoria</option>
      </select>
      <label style="font-size:12px;color:var(--muted)">
        Revisor
        <input type="text" id="globalReviewer" value="Jhiovana" style="width:110px;margin-left:4px" />
      </label>
    </div>
    <div class="filters">
      <span id="saveStatus" class="status-toast" aria-live="polite"></span>
      <button type="button" class="btn-primary" id="btnBatchAccept" title="Aplica a recomendação da auditoria">
        Aceitar recomendações
      </button>
      <button type="button" class="btn-ghost" id="btnExportJson">Exportar JSON</button>
      <button type="button" class="btn-ghost" id="btnExportCsv">Exportar CSV</button>
    </div>
  </div>

  <div class="workspace">
    <aside class="sidebar" id="sectionList" aria-label="Lista de seções"></aside>

    <section class="pane" id="bronzePane" aria-label="Camada Bronze">
      <div class="pane-header">
        <span class="pane-title">1. Bronze · Original</span>
        <span id="driftBadge" class="badge badge-approved">SHA-256 íntegro</span>
      </div>
      <div class="provenance-row">
        <a id="bronzeUrl" href="#" target="_blank" rel="noopener noreferrer">-</a>
        <span id="bronzeCollected" class="mono" style="color:var(--muted)">-</span>
      </div>
      <details class="meta-disclosure">
        <summary>Hashes SHA-256 (Bronze)</summary>
        <div class="meta-disclosure-body">
          <div class="meta-line"><span>Arquivo bruto</span><code id="bronzeFileSha">-</code></div>
          <div class="meta-line"><span>Texto extraído</span><code id="bronzeTextSha">-</code></div>
        </div>
      </details>

      <h2 class="subhead">Excerto bruto (Bronze)</h2>
      <div class="code-box" id="bronzeRawExcerpt"></div>

      <h2 class="subhead">Diff Bronze → Silver</h2>
      <div class="code-box" id="visualDiffBox"></div>
    </section>

    <section class="pane" id="silverPane" aria-label="Camada Silver Pai-Filho">
      <div class="pane-header">
        <span class="pane-title">2. Silver · Pai-Filho</span>
        <span id="currentDecisionBadge" class="badge badge-pending">PENDENTE</span>
      </div>

      <div id="auditAlertBanner" class="alert-banner" style="display:none"></div>

      <div class="field-grid">
        <div class="field-group">
          <label for="editEscopo">Escopo</label>
          <select id="editEscopo">
            <option value="medicamento_regra">medicamento_regra</option>
            <option value="exame_acesso_sisreg">exame_acesso_sisreg</option>
            <option value="exame_documentacao">exame_documentacao</option>
            <option value="geral">geral</option>
          </select>
        </div>
        <div class="field-group">
          <label for="editInstituicao">Instituição</label>
          <select id="editInstituicao">
            <option value="SES-DF">SES-DF</option>
            <option value="MS-PFPB">MS-PFPB</option>
            <option value="MS-CEAF">MS-CEAF</option>
            <option value="MS-DAF">MS-DAF</option>
          </select>
        </div>
        <div class="field-group">
          <label for="editCanal">Canal</label>
          <select id="editCanal">
            <option value="farmacia_popular">farmacia_popular</option>
            <option value="ubs">ubs</option>
            <option value="atencao_secundaria">atencao_secundaria</option>
            <option value="ceaf">ceaf</option>
            <option value="cesaf">cesaf</option>
            <option value="cbaf">cbaf</option>
            <option value="geral">geral</option>
          </select>
        </div>
      </div>

      <details class="meta-disclosure">
        <summary>SHA-256 da seção Pai</summary>
        <div class="meta-disclosure-body">
          <div class="meta-line"><span>Seção assinada</span><code id="silverSectionSha">-</code></div>
        </div>
      </details>

      <label class="field-label" for="silverTextEditor">Texto curado da seção Pai</label>
      <textarea id="silverTextEditor" class="editor"></textarea>

      <div class="decision-box">
        <div class="decision-inputs">
          <div class="field-group">
            <label for="decisionReviewer">Revisor(a)</label>
            <input type="text" id="decisionReviewer" placeholder="Nome do revisor" />
          </div>
          <div class="field-group">
            <label for="decisionRationale">Justificativa de auditoria</label>
            <input type="text" id="decisionRationale" placeholder="Motivo da decisão..." />
          </div>
        </div>
        <div class="decision-actions">
          <button type="button" class="btn-approve" id="btnApprove">Aprovar</button>
          <button type="button" class="btn-correct" id="btnCorrect">Corrigir texto</button>
          <button type="button" class="btn-suspend" id="btnSuspend">Suspender</button>
          <button type="button" class="btn-reject" id="btnReject">Rejeitar</button>
        </div>
      </div>

      <h2 class="subhead">Child Chunks vetorizáveis</h2>
      <div id="childChunksContainer"></div>
    </section>
  </div>

  <script>
    const INITIAL_STATE = __STATE_JSON__;
    const STORAGE_KEY = "remedia_complementares_decisions_v1";

    let state = JSON.parse(JSON.stringify(INITIAL_STATE));
    let decisions = state.decisions_payload.decisions || {};
    let currentSectionId = state.parents.length > 0 ? state.parents[0].section_id : null;

    function esc(value) {
      return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    if (window.location.protocol.startsWith("http")) {
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (e) {}
    } else {
      try {
        const savedRaw = localStorage.getItem(STORAGE_KEY);
        if (savedRaw) {
          const saved = JSON.parse(savedRaw);
          for (const [secId, dec] of Object.entries(saved)) {
            const parent = state.parents.find(p => p.section_id === secId);
            if (
              parent &&
              dec.source_text_sha256 === parent.source_text_sha256 &&
              dec.section_sha256 === parent.section_sha256
            ) {
              decisions[secId] = dec;
            }
          }
        }
      } catch (e) {
        console.warn("localStorage indisponível:", e);
      }
    }

    async function sha256Hex(text) {
      if (window.crypto && window.crypto.subtle) {
        const buf = new TextEncoder().encode(text);
        const hashBuf = await window.crypto.subtle.digest("SHA-256", buf);
        return Array.from(new Uint8Array(hashBuf)).map(b => b.toString(16).padStart(2, "0")).join("");
      }
      return "sha256-local-fallback";
    }

    function populateSourceFilter() {
      const sel = document.getElementById("filterSource");
      const seen = new Set();
      state.parents.forEach(p => {
        if (!seen.has(p.source_id)) {
          seen.add(p.source_id);
          const opt = document.createElement("option");
          opt.value = p.source_id;
          opt.textContent = `${p.source_id} — ${p.title.slice(0, 48)}`;
          sel.appendChild(opt);
        }
      });
    }

    function updateKPIs() {
      let total = state.parents.length;
      let counts = { pending: 0, approved: 0, corrected: 0, suspended: 0, rejected: 0 };
      state.parents.forEach(p => {
        const st = (decisions[p.section_id]?.decision || p.review_status || "pending");
        counts[st] = (counts[st] || 0) + 1;
      });
      document.getElementById("kpiTotal").textContent = total;
      document.getElementById("kpiPending").textContent = counts.pending || 0;
      document.getElementById("kpiApproved").textContent = counts.approved || 0;
      document.getElementById("kpiCorrected").textContent = counts.corrected || 0;
      document.getElementById("kpiSuspended").textContent = counts.suspended || 0;
      document.getElementById("kpiRejected").textContent = counts.rejected || 0;
      const pct = state.cleaning_report?.token_reduction_pct_body ?? 0;
      document.getElementById("kpiTokenSave").textContent = `${pct}%`;
    }

    function computeLineDiff(rawText, cleanText) {
      const rawLines = (rawText || "").split(/\r?\n/).map(l => l.trim()).filter(Boolean);
      const cleanSet = new Set((cleanText || "").split(/\r?\n/).map(l => l.trim()).filter(Boolean));
      const htmlParts = [];
      rawLines.slice(0, 40).forEach(line => {
        const escaped = esc(line);
        if (cleanSet.has(line)) {
          htmlParts.push(`<div>  ${escaped}</div>`);
        } else {
          htmlParts.push(`<div class="diff-removed">- ${escaped}</div>`);
        }
      });
      return htmlParts.join("");
    }

    function renderSidebar() {
      const listEl = document.getElementById("sectionList");
      listEl.innerHTML = "";
      const q = document.getElementById("filterSearch").value.toLowerCase().trim();
      const srcFilter = document.getElementById("filterSource").value;
      const stFilter = document.getElementById("filterStatus").value;
      const alertFilter = document.getElementById("filterAlert").value;

      const filtered = state.parents.filter(p => {
        const dec = decisions[p.section_id] || {};
        const st = dec.decision || p.review_status;
        const heading = p.section_heading || p.section_title || "";
        if (srcFilter && p.source_id !== srcFilter) return false;
        if (stFilter && st !== stFilter) return false;
        if (alertFilter === "with_alert" && !p.audit_alert) return false;
        if (q) {
          const hay = `${p.section_id} ${p.source_id} ${p.title} ${heading} ${p.text}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      filtered.forEach(p => {
        const dec = decisions[p.section_id] || {};
        const st = dec.decision || p.review_status;
        const heading = p.section_heading || p.section_title || "";
        const chCount = state.children.filter(c => c.parent_section_id === p.section_id).length;
        const item = document.createElement("div");
        item.className = "section-item" + (p.section_id === currentSectionId ? " active" : "");
        item.onclick = () => {
          currentSectionId = p.section_id;
          renderSidebar();
          renderDetail();
        };
        const alertTag = p.audit_alert ? '<span class="tag-alert">alerta</span>' : "";
        item.innerHTML = `
          <div class="sec-top">
            <span class="sec-id">${esc(p.section_id)}${alertTag}</span>
            <span class="badge badge-${esc(st)}">${esc(st)}</span>
          </div>
          <div class="sec-title">${esc(heading)}</div>
          <div class="sec-meta">
            <span>${esc(p.instituicao)}</span>
            <span>· ${esc(p.canal_servico)}</span>
            <span>· ${chCount} chunks</span>
          </div>
        `;
        listEl.appendChild(item);
      });
    }

    function renderDetail() {
      const parent = state.parents.find(p => p.section_id === currentSectionId);
      if (!parent) return;
      const dec = decisions[parent.section_id] || {};
      const st = dec.decision || parent.review_status;
      const rec = parent.recommended_decision || parent.recommended_status || "approved";

      const urlEl = document.getElementById("bronzeUrl");
      urlEl.href = parent.source_url;
      urlEl.textContent = parent.source_url;
      document.getElementById("bronzeCollected").textContent = `${parent.collected_at_utc} (${parent.version || "snapshot"})`;
      document.getElementById("bronzeFileSha").textContent = parent.source_sha256;
      document.getElementById("bronzeTextSha").textContent = parent.source_text_sha256;
      document.getElementById("bronzeRawExcerpt").textContent = parent.raw_excerpt || parent.text;

      const effectiveText = dec.edited_text || parent.text;
      document.getElementById("visualDiffBox").innerHTML = computeLineDiff(parent.raw_excerpt, effectiveText);

      const badge = document.getElementById("currentDecisionBadge");
      badge.className = `badge badge-${st}`;
      badge.textContent = st.toUpperCase();

      const alertBanner = document.getElementById("auditAlertBanner");
      if (parent.audit_alert) {
        alertBanner.style.display = "block";
        alertBanner.innerHTML = `<strong>Alerta da auditoria:</strong> ${esc(parent.audit_alert)} <br/><span>Recomendação:</span> <code>${esc(rec)}</code>`;
      } else {
        alertBanner.style.display = "none";
      }

      document.getElementById("editEscopo").value = dec.escopo || parent.escopo;
      document.getElementById("editInstituicao").value = dec.instituicao || parent.instituicao;
      document.getElementById("editCanal").value = dec.canal_servico || parent.canal_servico;
      document.getElementById("silverSectionSha").textContent = dec.section_sha256 || parent.section_sha256;
      document.getElementById("silverTextEditor").value = effectiveText;

      const globalRev = document.getElementById("globalReviewer").value || "Jhiovana";
      document.getElementById("decisionReviewer").value = dec.reviewer || globalRev;
      document.getElementById("decisionRationale").value = dec.rationale || (parent.audit_alert || "Validado conforme fonte normativa oficial.");

      const childContainer = document.getElementById("childChunksContainer");
      childContainer.innerHTML = "";
      const children = state.children.filter(c => c.parent_section_id === parent.section_id);
      if (children.length === 0 || st === "rejected" || st === "suspended") {
        childContainer.innerHTML = `<div class="empty-note">Esta seção (${esc(st)}) não emite Child Chunks para o índice vetorial Gold.</div>`;
      } else {
        children.forEach(c => {
          const card = document.createElement("div");
          card.className = "child-card";
          const hdr = c.contextual_header || c.context_header || "";
          card.innerHTML = `
            <span class="child-header">${esc(c.chunk_id)} · ${esc(hdr)}</span>
            <div class="child-body">${esc(c.clean_body || c.text)}</div>
          `;
          childContainer.appendChild(card);
        });
      }
    }

    async function applyDecision(decisionType) {
      const parent = state.parents.find(p => p.section_id === currentSectionId);
      if (!parent) return;
      const editedText = document.getElementById("silverTextEditor").value.trim();
      const reviewer = document.getElementById("decisionReviewer").value.trim() || document.getElementById("globalReviewer").value.trim() || "Jhiovana";
      const rationale = document.getElementById("decisionRationale").value.trim() || "Revisão humana concluída no Painel Visual.";
      const newSha = await sha256Hex(editedText);
      const nowUtc = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");

      const entry = {
        section_id: parent.section_id,
        source_id: parent.source_id,
        title: parent.title,
        section_heading: parent.section_heading || parent.section_title || "",
        decision: decisionType,
        recommended_decision: parent.recommended_decision || "approved",
        audit_alert: parent.audit_alert,
        reviewer: reviewer,
        reviewed_at_utc: nowUtc,
        rationale: rationale,
        section_sha256: newSha,
        source_text_sha256: parent.source_text_sha256,
        edited_text: editedText !== parent.text ? editedText : null,
        escopo: document.getElementById("editEscopo").value,
        instituicao: document.getElementById("editInstituicao").value,
        canal_servico: document.getElementById("editCanal").value,
        territory: parent.territory || "DF",
        vigente: parent.vigente,
      };

      decisions[parent.section_id] = entry;
      parent.review_status = decisionType;
      parent.section_sha256 = newSha;
      await persistDecisions();
      updateKPIs();
      renderSidebar();
      renderDetail();
    }

    async function batchAcceptRecommendations() {
      const reviewer = document.getElementById("globalReviewer").value.trim() || "Jhiovana";
      const nowUtc = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
      for (const parent of state.parents) {
        const rec = parent.recommended_decision || parent.recommended_status || "approved";
        decisions[parent.section_id] = {
          section_id: parent.section_id,
          source_id: parent.source_id,
          title: parent.title,
          section_heading: parent.section_heading || parent.section_title || "",
          decision: rec,
          recommended_decision: rec,
          audit_alert: parent.audit_alert,
          reviewer: reviewer,
          reviewed_at_utc: nowUtc,
          rationale: parent.audit_alert || "Aprovado após inspeção de limpeza Bronze->Silver e cabeçalho Pai-Filho.",
          section_sha256: parent.section_sha256,
          source_text_sha256: parent.source_text_sha256,
          edited_text: null,
          escopo: parent.escopo,
          instituicao: parent.instituicao,
          canal_servico: parent.canal_servico,
          territory: parent.territory || "DF",
          vigente: parent.vigente,
        };
        parent.review_status = rec;
      }
      await persistDecisions();
      updateKPIs();
      renderSidebar();
      renderDetail();
    }

    async function persistDecisions() {
      const statusEl = document.getElementById("saveStatus");
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions));
      } catch (e) {}

      if (window.location.protocol.startsWith("http")) {
        try {
          const resp = await fetch("/api/decisions", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ decisions }),
          });
          if (resp.ok) {
            statusEl.textContent = "Salvo em disco (decisoes-revisao.json)";
            return;
          }
        } catch (err) {}
      }
      statusEl.textContent = "Salvo no navegador (use Exportar JSON para gravar)";
    }

    function downloadFile(filename, content, mimeType) {
      const blob = new Blob([content], { type: mimeType });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }

    document.getElementById("btnApprove").onclick = () => applyDecision("approved");
    document.getElementById("btnCorrect").onclick = () => applyDecision("corrected");
    document.getElementById("btnSuspend").onclick = () => applyDecision("suspended");
    document.getElementById("btnReject").onclick = () => applyDecision("rejected");
    document.getElementById("btnBatchAccept").onclick = () => batchAcceptRecommendations();

    document.getElementById("btnExportJson").onclick = () => {
      const payload = {
        project: "RemedIA",
        corpus: "fontes-complementares-c01-c17",
        updated_at_utc: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
        decisions: decisions,
      };
      downloadFile("decisoes-revisao.json", JSON.stringify(payload, null, 2), "application/json;charset=utf-8");
    };

    document.getElementById("btnExportCsv").onclick = () => {
      const headers = ["section_id","source_id","section_heading","escopo","instituicao","canal_servico","decision","reviewer","reviewed_at_utc","rationale","section_sha256"];
      const rows = [headers.join(",")];
      state.parents.forEach(p => {
        const d = decisions[p.section_id] || {};
        const heading = p.section_heading || p.section_title || "";
        const vals = [
          p.section_id,
          p.source_id,
          `"${heading.replace(/"/g, '""')}"`,
          d.escopo || p.escopo,
          d.instituicao || p.instituicao,
          d.canal_servico || p.canal_servico,
          d.decision || p.review_status,
          `"${(d.reviewer || "").replace(/"/g, '""')}"`,
          d.reviewed_at_utc || "",
          `"${(d.rationale || "").replace(/"/g, '""')}"`,
          d.section_sha256 || p.section_sha256
        ];
        rows.push(vals.join(","));
      });
      downloadFile("fila-revisao.csv", rows.join("\n"), "text/csv;charset=utf-8");
    };

    ["filterSearch", "filterSource", "filterStatus", "filterAlert"].forEach(id => {
      document.getElementById(id).addEventListener("input", renderSidebar);
      document.getElementById(id).addEventListener("change", renderSidebar);
    });

    populateSourceFilter();
    updateKPIs();
    renderSidebar();
    renderDetail();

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
        .replace("__STATE_JSON__", state_json)
    )


def build_review_artifacts(
    curation_dir: Path = CURATION_DIR,
    panel_html_path: Path | None = None,
    queue_csv_path: Path | None = None,
    decisions_path: Path | None = None,
    manifest_path: Path = MANIFEST_PATH,
    data_dir: Path = ROOT / "data",
) -> dict[str, Any]:
    """Generate or refresh `decisoes-revisao.json`, `fila-revisao.csv`, and `painel-revisao.html`."""
    panel_html_path = panel_html_path or (curation_dir / "painel-revisao.html")
    queue_csv_path = queue_csv_path or (curation_dir / "fila-revisao.csv")
    decisions_path = decisions_path or (curation_dir / "decisoes-revisao.json")

    parent_path = curation_dir / "parent_sections.jsonl"
    child_path = curation_dir / "child_chunks.jsonl"
    report_path = curation_dir / "token_cleaning_report.json"
    drift_path = curation_dir / "drift_report.json"

    if not parent_path.exists() or not child_path.exists():
        build_silver_layer(
            manifest_path=manifest_path,
            data_dir=data_dir,
            silver_dir=curation_dir,
        )

    parents = load_jsonl(parent_path)
    children = load_jsonl(child_path)
    cleaning_report = load_json(report_path, {})
    drift_report = load_json(drift_path, {"status": "ok"})

    decisions_payload = ensure_decisions_ledger(parents, decisions_path=decisions_path)
    export_review_queue_csv(
        parents,
        children,
        decisions_payload,
        csv_path=queue_csv_path,
    )
    html_content = render_review_panel_html(
        parents=parents,
        children=children,
        cleaning_report=cleaning_report,
        drift_report=drift_report,
        decisions_payload=decisions_payload,
    )
    panel_html_path.parent.mkdir(parents=True, exist_ok=True)
    panel_html_path.write_text(html_content, encoding="utf-8")

    return {
        "panel_html_path": str(panel_html_path),
        "queue_csv_path": str(queue_csv_path),
        "decisions_path": str(decisions_path),
        "total_parent_sections": len(parents),
        "total_child_chunks": len(children),
    }


def serve_review_panel(port: int = 8765, curation_dir: Path = CURATION_DIR) -> None:
    """Run local HTTP server so browser decisions save directly to disk."""
    panel_html_path = curation_dir / "painel-revisao.html"
    queue_csv_path = curation_dir / "fila-revisao.csv"
    decisions_path = curation_dir / "decisoes-revisao.json"

    build_review_artifacts(
        curation_dir=curation_dir,
        panel_html_path=panel_html_path,
        queue_csv_path=queue_csv_path,
        decisions_path=decisions_path,
    )

    write_lock = threading.Lock()

    class ReviewHandler(BaseHTTPRequestHandler):
        def _safe_write(self, data: bytes) -> None:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                # Navegador cancelou conexão especulativa ou recarregou a aba antes do fim do stream
                return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in {"/", "/painel-revisao.html"}:
                content = panel_html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self._safe_write(content)
            elif parsed.path == "/api/decisions":
                content = decisions_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self._safe_write(content)
            elif parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self.send_error(404, "Not Found")

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/decisions":
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8")
                body = json.loads(raw_body)
                payload = {
                    "project": "RemedIA",
                    "corpus": "fontes-complementares-c01-c17",
                    "updated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "decisions": body.get("decisions", {}),
                }
                with write_lock:
                    decisions_path.write_text(
                        json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    build_silver_layer(
                        manifest_path=MANIFEST_PATH,
                        data_dir=ROOT / "data",
                        silver_dir=curation_dir,
                    )
                    build_review_artifacts(
                        curation_dir=curation_dir,
                        panel_html_path=panel_html_path,
                        queue_csv_path=queue_csv_path,
                        decisions_path=decisions_path,
                    )
                resp = json.dumps({"status": "saved"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
            else:
                self.send_error(404, "Not Found")

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), ReviewHandler)
    server.daemon_threads = True
    print(f"Painel Visual RemedIA ativo em: http://127.0.0.1:{port}")
    server.serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate or serve the RemedIA Visual Human Review Panel (C01-C17)."
    )
    parser.add_argument(
        "--build-static",
        action="store_true",
        help="Build self-contained HTML review panel, CSV queue, and JSON ledger.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start local HTTP server to persist decisions directly from the browser.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for --serve (default: 8765).",
    )
    parser.add_argument(
        "--silver-dir",
        type=Path,
        default=CURATION_DIR,
        help="Silver curation directory (default: data/curation/complementares).",
    )
    args = parser.parse_args()

    result = build_review_artifacts(curation_dir=args.silver_dir)
    print(
        f"Painel Visual gerado: {result['panel_html_path']} "
        f"({result['total_parent_sections']} secoes Pai, {result['total_child_chunks']} chunks Filho)"
    )
    if args.serve:
        serve_review_panel(port=args.port, curation_dir=args.silver_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
