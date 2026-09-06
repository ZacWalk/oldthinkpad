# AGENTS.md — OldThinkPad

[OldThinkPad](https://oldthinkpad.com) is a service and restoration reference for
vintage IBM portables, ThinkPads and docks (1989–1999). Machine reference pages,
vector drawings and site-wide lookup indexes are generated offline from IBM's own
maintenance manuals, PSREF books and curated specification CSVs, then served as a
lightweight Flask app on Google App Engine Standard.

## Tech Stack

- **Runtime:** Python 3.13 · Flask · Jinja2 · Gunicorn (`entrypoint: gunicorn -b :$PORT main:app`)
- **Hosting:** Google App Engine Standard, GCP project `oldthinkpad` (`automatic_scaling: max_instances: 2`)
- **Frontend:** Vanilla ES6 JavaScript, dark ThinkPad CSS theme, vendored Three.js (`web/static/js/vendor/three.module.js`, `OrbitControls.js`) for interactive 3D reconstructions
- **Local dev port:** `8083` (`http://localhost:8083`)
- **Generator / test deps:** `requirements-dev.txt` (PyMuPDF, BeautifulSoup, lxml, PyYAML, Black, pytest) installed into `.venv` — never deployed to App Engine

## Project Layout

```
oldthinkpad/
├── dd.ps1                    # Site CLI (run, gen, format, test, deploy, help)
├── requirements-dev.txt      # Offline generator, formatter & test dependencies
├── golden.csv                # Generated merged machine specs (built by tools/build_golden.py)
├── golden-corrections.csv    # Cited manual corrections overlaid onto golden.csv
├── golden-extras.csv         # Cited bus/CMOS additions overlaid onto golden.csv
├── macdat-specs*.csv         # Build-only survey inputs (NEVER exposed on the site)
├── products-site.csv         # IBM export records (machine types & model codes)
├── docs/
│   ├── service-references.md # How tools/partsgen builds pages and where changes belong
│   └── models.md             # 3D model specs, coordinate rules and rendering workflow
├── tools/
│   ├── build_golden.py       # Merges root CSVs into golden.csv
│   ├── render_models.py      # Checks 3D model specs and renders WebP posters/brand art
│   └── partsgen/             # Offline generator: PDFs + golden.csv -> HTML, SVGs, lookup CSVs
└── web/                      # App Engine deployment root
    ├── app.yaml              # Runtime, scaling cap (max_instances: 2), PDF canonical headers
    ├── .gcloudignore         # Excludes tests/, tools/, caches, staging dirs, screenshot.png
    ├── requirements.txt      # Production runtime dependencies only
    ├── main.py               # Flask app, catalogue (MACHINES), routes, CSV cache, CSP/headers
    ├── post_codes.py         # IBM POST / PQA / PC-Doctor error-code matcher
    ├── data/
    │   ├── library_documents.json # Curated PDF metadata and download aliases
    │   ├── models/*.json     # 3D model geometry specs (sources stripped by /api/models)
    │   ├── fru_index.csv     # Generated FRU lookup index (do not hand-edit)
    │   └── post_codes.csv    # Generated error-code lookup index (do not hand-edit)
    ├── templates/            # Jinja2 templates + generated parts/<mt>.html
    ├── static/               # CSS, JS, PDFs, WebP renders, generated images/parts/*.svg, synced assets
    └── tests/                # Regression tests (test_pages, test_partsgen, test_post_lookup, test_models)
```

## Routes (`web/main.py`)

| Route | Purpose |
| --- | --- |
| `/` | Machine catalogue (`MACHINES`, `MACHINE_FAMILIES`) with featured 701C butterfly model |
| `/parts/<code>` | Generated service reference for a 4-digit machine type (`/parts/<code>/` 301s to `/parts/<code>`) |
| `/library` | Searchable IBM PDF document library (`library_documents.json` + `web/static/pdf/`) |
| `/fru` | FRU part-number lookup (reads `fru_index.csv`, cached in memory by `(path, mtime_ns, size)`) |
| `/error-codes` | Numeric POST/PQA/PC-Doctor lookup (reads `post_codes.csv`, cached by `(path, mtime_ns, size)`) |
| `/models` | Interactive 3D workbench (`/api/models/<code>.json` strips build-only `sources`) |
| `/about` | Archive overview, source guidance and cross-site cards |
| `/health` | Health check (`"ok"`, 200 `text/plain`; exempt from canonical-host 301; `Disallow: /health` in `robots.txt`) |
| `/favicon.ico`, `/robots.txt`, `/sitemap.xml` | Icons, crawler rules and public HTML sitemap (PDFs intentionally omitted) |
| `404`, `500` | Custom `404.html` and `500.html` error pages (`noindex, follow`, no canonical link) |

## CLI Commands (`dd.ps1`)

- `.\dd.ps1 run` — Creates `.venv` on first run, checks port `8083`, starts Flask locally
- `.\dd.ps1 gen` — Runs `tools.build_golden` then `tools.partsgen` to regenerate `golden.csv`, all pages, SVGs and lookup CSVs
- `.\dd.ps1 format` / `.\dd.ps1 format --check` — Runs `.venv` Black on `web/` and `tools/`
- `.\dd.ps1 test` — Runs `web/tests/` via `.venv` pytest (falls back to `unittest discover`)
- `.\dd.ps1 deploy` — Hard-pinned to GCP project `oldthinkpad` (`gcloud app deploy` from `web/`)
- `.\dd.ps1 help` — Prints usage

Single-machine regeneration: `.\.venv\Scripts\python.exe -m tools.partsgen 2630` (rebuilds one page and its drawings without touching lookups).

## Architecture & Operational Invariants

- **Generated artifacts are never hand-edited:** `web/templates/parts/*.html`, `web/static/images/parts/**/*.svg`, `web/data/fru_index.csv` and `web/data/post_codes.csv` are owned by `tools/partsgen`. Edit inputs (`golden-corrections.csv`, `golden-extras.csv`, `tools/partsgen/sources.py`, `web/data/library_documents.json`, or `MACHINES` in `web/main.py`) and regenerate. See `docs/service-references.md`.
- **Atomic generator publication:** `tools/partsgen` stages every output into a same-filesystem `.partsgen-stage-*` directory before publishing. Full builds swap directories and lookup CSVs only after every machine and index succeeds, rolling back and deleting staging on failure so a broken run never leaves a mixed-generation site. Partial builds atomically replace only their generated files via `os.replace`.
- **In-memory CSV lookup cache:** `/fru` and `/error-codes` load parsed rows through `_load_csv_rows()`, keyed on `(path, mtime_ns, size)` so repeated requests avoid re-parsing while edits or test fixture swaps invalidate automatically.
- **Security headers & CSP:** `_security_headers` sets `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy` (pinning the exact SHA-256 hash of the Three.js `<script type="importmap">` with no `'unsafe-inline'` or `'unsafe-eval'`; skipped on `application/pdf` so local dev PDF viewing works), and HSTS on App Engine (`_IS_PROD`). Non-canonical hosts 301-redirect to `SITE_URL`, except localhost and `/health`.
- **Shared portfolio components:** Do **not** edit synced shared files directly inside this site:
  - `web/templates/_site_cards.html`, `web/templates/_site_menu.html`
  - `web/static/site-cards/*`, `web/static/site-menu/*`, `web/static/reading/*`
  Maintain them at the portfolio root and propagate via `tools\sync_site_cards.ps1`.
- **JSON-LD conventions:** The home page declares a `WebSite` with `@id: "https://oldthinkpad.com/#website"` and `author` referencing `SITE_AUTHOR` (`Person` `@id: "https://zacwalk.com/#zac"`). Each machine page emits a `@graph` containing a `TechArticle` (referencing `SITE_AUTHOR`, `https://oldthinkpad.com/#website`, and `isBasedOn` manuals) plus `BreadcrumbList`.
- **Template inventory test:** `test_every_template_is_covered` in `web/tests/test_pages.py` enumerates every file under `web/templates/` — update it whenever adding or removing a template.

## Strict Content Rules

1. **Never mention "MacDat" on anything served** — templates, HTML, JS, JSON (including `/api/models/*.json`), CSS, static assets or generated pages. `macdat-specs*.csv` is strictly an offline build input; `test_no_page_or_model_data_names_macdat` enforces this invariant.
2. **No spec-source or "how to read the spec table" notes on machine parts pages** (`web/templates/parts/*.html`, `tools/partsgen/page.py`, `tools/partsgen/specs.py`). Keep parts pages focused on technical reference data; archive provenance belongs on `/about`.
