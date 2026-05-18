# OldThinkPad

Live at [oldthinkpad.com](https://oldthinkpad.com).

![oldthinkpad.com](screenshot.png)

A website dedicated to vintage IBM ThinkPad laptops and the earliest IBM portables — a field guide spanning the PS/2 L40 SX in 1991 (the laptop that immediately predates the ThinkPad), through the original ThinkPad 700C in 1992, all the way to the 770 / 770Z at the end of the ’90s. The machines with magnesium roll cages, seven-row keyboards, the little red nub, latches that click, and service manuals that read like love letters to repairability.

## What's on the site

- **Model pages** — per-machine reference pages for each early ThinkPad and IBM portable (machine types under `web/templates/parts/`), covering specs, history, and notable details.
- **Document library** — a searchable index of original IBM service manuals, hardware maintenance guides, brochures, and reference material (`web/templates/library.html`, backed by `web/data/library_documents.json` and PDFs under `web/static/pdf/`).
- **Parts imagery** — photos and scans of the hardware under `web/static/images/parts/`.

## Project layout

- `dd.ps1` — PowerShell CLI: `run` (local dev server on port 8083) / `deploy` (App Engine, project `oldthinkpad`) / `help`.
- `parts.md` — working notes on the model lineup.
- `tools/` — helper scripts for extracting and processing source documents (`extracted_pdfs.json`).
- `web/` — the Flask app served on Google App Engine.
  - `app.yaml` — App Engine config.
  - `requirements.txt` — Python dependencies.
  - `main.py` — Flask entry point and routes (home, about, library, per-model pages, sitemap, 404).
  - `templates/` — Jinja templates: `base.html`, `index.html`, `about.html`, `library.html`, `404.html`, and per-model pages under `parts/` (machine-type files like `2603.html`, `2620.html`, `9546.html`, …).
  - `static/` — assets served to the browser.
    - `css/`, `js/`, `images/` — site styling, scripts, and photography.
    - `pdf/` — original IBM service manuals and reference PDFs.
  - `data/` — JSON driving content.
    - `library_documents.json` — curated metadata for PDFs in `static/pdf/`.
    - `parts_pdf_links.json` — optional MT-code → PDF mapping (loaded if present).
  - `tools/` — local web-side helpers.

## Running locally

From the repo root:

```powershell
.\dd.ps1 run
```

This creates `.venv/` on first run, installs `web/requirements.txt`, and starts the dev server at <http://localhost:8083>.

## Auditing part HTML

Install the development dependencies, then run the report-only cleanup audit:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m tools.reconcile_parts.cleanup_html
```

Add `--apply` to apply the guarded table-class and list-marker fixes. Ambiguous OCR artifacts are always report-only.

Use `--json` for line-numbered findings across every part template, or pass one
or more template basenames to restrict the audit:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.cleanup_html --json
.\.venv\Scripts\python.exe -m tools.reconcile_parts.cleanup_html 2603.html --json
```

## Deploying

```powershell
.\dd.ps1 deploy
```

Deploys `web/app.yaml` to GCP project `oldthinkpad` via `gcloud app deploy`.

