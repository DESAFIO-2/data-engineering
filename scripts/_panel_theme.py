"""Shared minimalist light/dark theme tokens and toggle helper for RemedIA HTML panels."""

from __future__ import annotations

THEME_HEAD_SNIPPET = """  <meta name="color-scheme" content="light dark" />
  <script>
    try {
      var savedScheme = localStorage.getItem("remedia_color_scheme");
      if (savedScheme === "light" || savedScheme === "dark") {
        document.querySelector('meta[name="color-scheme"]').content = savedScheme;
      }
    } catch (e) {}
  </script>"""

THEME_BASE_CSS = """    :root {
      --bg-light: #fafafa;
      --bg-dark: #0c0d10;
      --surface-light: #ffffff;
      --surface-dark: #13151a;
      --surface-subtle-light: #f4f4f5;
      --surface-subtle-dark: #1b1e25;
      --border-light: #e4e4e7;
      --border-dark: #272a33;
      --control-border-light: #71717a;
      --control-border-dark: #646b78;
      --ink-light: #18181b;
      --ink-dark: #f4f4f5;
      --muted-light: #52525b;
      --muted-dark: #a1a1aa;
      --accent-light: #0369a1;
      --accent-dark: #38bdf8;
      --accent-soft-light: rgba(3, 105, 161, 0.08);
      --accent-soft-dark: rgba(56, 189, 248, 0.11);
      --ok-light: #15803d;
      --ok-dark: #4ade80;
      --ok-soft-light: rgba(21, 128, 61, 0.08);
      --ok-soft-dark: rgba(74, 222, 128, 0.10);
      --warn-light: #b45309;
      --warn-dark: #fbbf24;
      --warn-soft-light: rgba(180, 83, 9, 0.08);
      --warn-soft-dark: rgba(251, 191, 36, 0.10);
      --danger-light: #b91c1c;
      --danger-dark: #f87171;
      --danger-soft-light: rgba(185, 28, 28, 0.08);
      --danger-soft-dark: rgba(248, 113, 113, 0.11);
      --pending-light: #6d28d9;
      --pending-dark: #c084fc;
      --pending-soft-light: rgba(109, 40, 217, 0.08);
      --pending-soft-dark: rgba(192, 132, 252, 0.11);
      --scrollbar-track-light: #f4f4f5;
      --scrollbar-track-dark: #13151a;
      --scrollbar-thumb-light: #71717a;
      --scrollbar-thumb-dark: #646b78;

      --bg: var(--bg-light);
      --surface: var(--surface-light);
      --surface-subtle: var(--surface-subtle-light);
      --border: var(--border-light);
      --control-border: var(--control-border-light);
      --ink: var(--ink-light);
      --muted: var(--muted-light);
      --accent: var(--accent-light);
      --accent-soft: var(--accent-soft-light);
      --ok: var(--ok-light);
      --ok-soft: var(--ok-soft-light);
      --warn: var(--warn-light);
      --warn-soft: var(--warn-soft-light);
      --danger: var(--danger-light);
      --danger-soft: var(--danger-soft-light);
      --pending: var(--pending-light);
      --pending-soft: var(--pending-soft-light);
      --scrollbar-track: var(--scrollbar-track-light);
      --scrollbar-thumb: var(--scrollbar-thumb-light);

      --sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, "JetBrains Mono", "Cascadia Code", Consolas, monospace;

      color-scheme: light dark;
      accent-color: var(--accent);
      scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);
    }

    :root:has(> head > meta[name="color-scheme"][content="dark"]) {
      color-scheme: dark;
      --bg: var(--bg-dark);
      --surface: var(--surface-dark);
      --surface-subtle: var(--surface-subtle-dark);
      --border: var(--border-dark);
      --control-border: var(--control-border-dark);
      --ink: var(--ink-dark);
      --muted: var(--muted-dark);
      --accent: var(--accent-dark);
      --accent-soft: var(--accent-soft-dark);
      --ok: var(--ok-dark);
      --ok-soft: var(--ok-soft-dark);
      --warn: var(--warn-dark);
      --warn-soft: var(--warn-soft-dark);
      --danger: var(--danger-dark);
      --danger-soft: var(--danger-soft-dark);
      --pending: var(--pending-dark);
      --pending-soft: var(--pending-soft-dark);
      --scrollbar-track: var(--scrollbar-track-dark);
      --scrollbar-thumb: var(--scrollbar-thumb-dark);
    }

    :root:has(> head > meta[name="color-scheme"][content="light"]) {
      color-scheme: light;
    }

    @media (prefers-color-scheme: dark) {
      :root:not(:has(> head > meta[name="color-scheme"][content="light"])) {
        --bg: var(--bg-dark);
        --surface: var(--surface-dark);
        --surface-subtle: var(--surface-subtle-dark);
        --border: var(--border-dark);
        --control-border: var(--control-border-dark);
        --ink: var(--ink-dark);
        --muted: var(--muted-dark);
        --accent: var(--accent-dark);
        --accent-soft: var(--accent-soft-dark);
        --ok: var(--ok-dark);
        --ok-soft: var(--ok-soft-dark);
        --warn: var(--warn-dark);
        --warn-soft: var(--warn-soft-dark);
        --danger: var(--danger-dark);
        --danger-soft: var(--danger-soft-dark);
        --pending: var(--pending-dark);
        --pending-soft: var(--pending-soft-dark);
        --scrollbar-track: var(--scrollbar-track-dark);
        --scrollbar-thumb: var(--scrollbar-thumb-dark);
      }
    }

    @supports (color: light-dark(white, black)) {
      :root {
        --bg: light-dark(var(--bg-light), var(--bg-dark));
        --surface: light-dark(var(--surface-light), var(--surface-dark));
        --surface-subtle: light-dark(var(--surface-subtle-light), var(--surface-subtle-dark));
        --border: light-dark(var(--border-light), var(--border-dark));
        --control-border: light-dark(var(--control-border-light), var(--control-border-dark));
        --ink: light-dark(var(--ink-light), var(--ink-dark));
        --muted: light-dark(var(--muted-light), var(--muted-dark));
        --accent: light-dark(var(--accent-light), var(--accent-dark));
        --accent-soft: light-dark(var(--accent-soft-light), var(--accent-soft-dark));
        --ok: light-dark(var(--ok-light), var(--ok-dark));
        --ok-soft: light-dark(var(--ok-soft-light), var(--ok-soft-dark));
        --warn: light-dark(var(--warn-light), var(--warn-dark));
        --warn-soft: light-dark(var(--warn-soft-light), var(--warn-soft-dark));
        --danger: light-dark(var(--danger-light), var(--danger-dark));
        --danger-soft: light-dark(var(--danger-soft-light), var(--danger-soft-dark));
        --pending: light-dark(var(--pending-light), var(--pending-dark));
        --pending-soft: light-dark(var(--pending-soft-light), var(--pending-soft-dark));
        --scrollbar-track: light-dark(var(--scrollbar-track-light), var(--scrollbar-track-dark));
        --scrollbar-thumb: light-dark(var(--scrollbar-thumb-light), var(--scrollbar-thumb-dark));
      }
    }

    .theme-opt-light { display: none; }
    .theme-opt-dark { display: inline; }

    :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-opt-light {
      display: inline;
    }
    :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-opt-dark {
      display: none;
    }

    @media (prefers-color-scheme: dark) {
      :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-opt-light {
        display: inline;
      }
      :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-opt-dark {
        display: none;
      }
    }

    @media (forced-colors: active) {
      button, input, select, textarea, .card, .table-wrapper, .meta-disclosure {
        border-color: ButtonText;
      }
      .section-item.active {
        outline: 2px solid Highlight;
      }
    }

    *, *::before, *::after { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: var(--sans);
      background: var(--bg);
      color: var(--ink);
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }
    .visually-hidden {
      position: absolute;
      width: 1px;
      height: 1px;
      padding: 0;
      margin: -1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
      border: 0;
    }
    .theme-toggle {
      background: transparent;
      color: var(--muted);
      border: 1px solid var(--control-border);
      border-radius: 6px;
      padding: 5px 10px;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      white-space: nowrap;
    }
    .theme-toggle:hover {
      color: var(--ink);
      background: var(--surface-subtle);
    }
    .theme-toggle:focus-visible,
    button:focus-visible,
    input:focus-visible,
    select:focus-visible,
    textarea:focus-visible,
    a:focus-visible,
    summary:focus-visible,
    [tabindex="0"]:focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }"""

THEME_TOGGLE_BUTTON_HTML = (
    '<button type="button" id="themeToggle" class="theme-toggle" '
    'title="Alternar entre tema claro e escuro">'
    '<span class="theme-opt-dark">Tema escuro</span>'
    '<span class="theme-opt-light">Tema claro</span>'
    "</button>"
)

THEME_TOGGLE_SCRIPT = """    (function initColorSchemeToggle() {
      const STORAGE_KEY = "remedia_color_scheme";
      const meta = document.querySelector('meta[name="color-scheme"]');
      const btn = document.getElementById("themeToggle");
      if (!meta || !btn) return;

      const darkMql = window.matchMedia("(prefers-color-scheme: dark)");
      function systemScheme() {
        return darkMql.matches ? "dark" : "light";
      }
      function readStored() {
        try {
          const val = localStorage.getItem(STORAGE_KEY);
          return val === "light" || val === "dark" ? val : null;
        } catch (e) {
          return null;
        }
      }
      function renderedScheme() {
        return readStored() || systemScheme();
      }

      btn.addEventListener("click", () => {
        const target = renderedScheme() === "dark" ? "light" : "dark";
        const sys = systemScheme();
        try {
          if (target !== sys) {
            localStorage.setItem(STORAGE_KEY, target);
            meta.content = target;
          } else {
            localStorage.removeItem(STORAGE_KEY);
            meta.content = "light dark";
          }
        } catch (e) {
          meta.content = target;
        }
      });

      window.addEventListener("storage", (ev) => {
        if (ev.key === STORAGE_KEY) {
          meta.content =
            ev.newValue === "light" || ev.newValue === "dark" ? ev.newValue : "light dark";
        }
      });
    })();"""
