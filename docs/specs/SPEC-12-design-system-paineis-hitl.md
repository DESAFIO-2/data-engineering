# SPEC-12 — Design System dos Painéis Visuais Minimalistas (HITL, Auditoria e Avaliação)

**Objetivo:** especificar os tokens visuais, tipografia, arquitetura de tema claro/escuro minimalista e padrões de componentes compartilhados pelos painéis HTML autocontidos do projeto **RemedIA** (`scripts/_panel_theme.py`), garantindo consistência entre a curadoria das fontes complementares (`painel-revisao.html`), a avaliação científica (`painel-avaliacao-complementares.html`) e o explorador do catálogo consolidado (`painel-v10.html`).

**Estado (2026-11-29):** Implementado em `scripts/_panel_theme.py`, `scripts/ingest/review_panel.py` e `scripts/eval/eval_complementares_matrix.py`. Migração pendente em `scripts/ingest/v10_review_panel.py` (`painel-v10.html`).

---

## 1. Princípios Visuais

1. **Minimalismo Obsidian / Preto Neutro no Modo Noturno:** eliminar fundos azul-ardósia saturados (`#0f172a`/`#1e293b`), gradientes decorativos e botões sólidos chamativos; usar superfícies neutras de alto contraste (`#0c0d10` fundo, `#13151a` superfície, `#1b1e25` hover/seleção) com bordas finas (`1px solid var(--border)`).
2. **Hierarquia por Tipografia e Borda (não por caixas pesadas):** métricas principais aparecem em faixa horizontal compacta (`.kpi-strip`) com `tabular-nums`, liberando altura útil para os painéis de leitura.
3. **Controles Outline Discretos:** badges e botões usam fundo translúcido sutil (`--*-soft`) e borda fina colorida sem preencher blocos inteiros de cor sólida.
4. **Divulgação Progressiva (`<details class="meta-disclosure">`):** metadados técnicos extensos (hashes `SHA-256`, JSON bruto de normalização `v9 -> v10`) ficam recolhidos por padrão em acordeões limpos, evitando poluição visual e estouro horizontal de texto.
5. **Tema Dual (`light-dark`) com Persistência Compartilhada:** chave única `remedia_color_scheme` no `localStorage` e botão `.theme-toggle` (`Tema claro` / `Tema escuro`) sincronizados entre todas as abas do RemedIA.

---

## 2. Tokens de Cor e Tipografia (`scripts/_panel_theme.py`)

### 2.1 Paleta Oficial

| Token CSS | Modo Escuro (Preto Obsidian) | Modo Claro (Minimalista) | Uso Principal |
| :--- | :--- | :--- | :--- |
| `--bg` | `#0c0d10` | `#fafafa` | Fundo base e barra de filtros |
| `--surface` | `#13151a` | `#ffffff` | Header, sidebar, cards e `<pre>` / `<textarea>` |
| `--surface-subtle` | `#1b1e25` | `#f4f4f5` | Hover, item ativo, fundo de destaque |
| `--border` | `#272a33` | `#e4e4e7` | Divisores de painel e bordas de cards |
| `--control-border` | `#646b78` | `#71717a` | Bordas de inputs, selects e botões |
| `--ink` | `#f4f4f5` | `#18181b` | Texto principal |
| `--muted` | `#a1a1aa` | `#52525b` | Rótulos, subtítulos, IDs secundários |
| `--accent` / `--accent-soft` | `#38bdf8` / `rgba(56,189,248,0.11)` | `#0369a1` / `rgba(3,105,161,0.08)` | Links, borda ativa e ação de correção/normalização |
| `--ok` / `--ok-soft` | `#4ade80` / `rgba(74,222,128,0.10)` | `#15803d` / `rgba(21,128,61,0.08)` | Status `approved`, `exata`, `Pass` |
| `--warn` / `--warn-soft` | `#fbbf24` / `rgba(251,191,36,0.10)` | `#b45309` / `rgba(180,83,9,0.08)` | Alertas, `suspended`, `parcial` |
| `--danger` / `--danger-soft` | `#f87171` / `rgba(248,113,113,0.11)` | `#b91c1c` / `rgba(185,28,28,0.08)` | Status `rejected`, exclusões |
| `--pending` / `--pending-soft` | `#c084fc` / `rgba(192,132,252,0.11)` | `#6d28d9` / `rgba(109,40,217,0.08)` | Status `pending` |

### 2.2 Tipografia e Acessibilidade

- **Sans (`--sans`):** `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`.
- **Mono (`--mono`):** `ui-monospace, "JetBrains Mono", "Cascadia Code", Consolas, monospace` (usada para IDs, códigos REME-DF, hashes, KPIs numéricos e trechos literais).
- **Foco e Alto Contraste:** `:focus-visible` com `outline: 2px solid var(--accent); outline-offset: 2px;`, classe `.visually-hidden`, e `@media (forced-colors: active)` preservando bordas e seleção ativa.

---

## 3. Arquitetura de Layout por Tipo de Painel

### 3.1 Painéis Split-View de 3 Colunas (`painel-revisao.html` e `painel-v10.html`)

1. **Header compacto (`padding: 12px 20px`):**
   - Esquerda: `.brand-tag` em `monospace` (`REMEDIA · HITL` ou `REMEDIA · CATÁLOGO V10`) + `<h1>` (`16px`, `font-weight: 600`).
   - Direita: `.kpi-strip` em linha única (número em `strong` monospace + rótulo em `muted`) + botão `.theme-toggle`.
2. **Toolbar (`padding: 8px 20px`):**
   - Campo de busca + selects de filtro (`Fonte`, `Status/Modo`) + contador discreto em `--muted`.
3. **Workspace (`grid-template-columns: 272px 1fr 1.15fr` para HITL ou `296px 1fr 1.05fr` para `v10`, `min-height: 0`):**
   - **Sidebar:** lista com `border-bottom: 1px solid var(--border)` e `border-left: 2px solid transparent` (`.active` ganha `background: var(--surface-subtle); border-left-color: var(--accent)`).
   - **Painel Central (Origem / Bronze):** link/fonte oficial, metadados em `<details class="meta-disclosure">` e caixa `.code-box` com texto literal extraído.
   - **Painel Direito (Curado / Gold):** ficha limpa do item, divulgações recolhíveis para JSON de normalização (`white-space: pre-wrap; overflow-wrap: anywhere`) e evidências indexadas no ChromaDB.

### 3.2 Painéis de Relatório (`painel-avaliacao-complementares.html`)

- Container centralizado `.page` (`max-width: 1080px`) com `.topbar`, `.grid` de cards comparativos (`.card-featured` com `--control-border`) e `.table-wrapper` com cabeçalhos em `--surface-subtle`.

---

## 4. Contrato Técnico de Reutilização

Todo script gerador de painel HTML em `scripts/` deve importar obrigatoriamente de [scripts/_panel_theme.py](../../scripts/_panel_theme.py):
- `THEME_HEAD_SNIPPET` (substituindo `__THEME_HEAD__`)
- `THEME_BASE_CSS` (substituindo `__THEME_CSS__`)
- `THEME_TOGGLE_BUTTON_HTML` (substituindo `__THEME_TOGGLE__`)
- `THEME_TOGGLE_SCRIPT` (substituindo `__THEME_SCRIPT__`)

Nenhuma cor fixa hexadecimal de tema deve ser declarada diretamente dentro dos templates de painéis individuais; utilizar sempre `var(--bg)`, `var(--surface)`, `var(--surface-subtle)`, `var(--border)`, `var(--ink)`, `var(--muted)`, `var(--accent)`, `var(--ok)`, `var(--warn)`, `var(--danger)` e `var(--pending)`.
