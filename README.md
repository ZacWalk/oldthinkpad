# OldThinkPad

A website dedicated to vintage IBM ThinkPad laptops and the earliest IBM portables — a field guide spanning the PS/2 L40 SX in 1991 (the laptop that immediately predates the ThinkPad), through the original ThinkPad 700C in 1992, all the way to the 770 / 770Z at the end of the ’90s. The machines with magnesium roll cages, seven-row keyboards, the little red nub, latches that click, and service manuals that read like love letters to repairability.

## What's on the site

- **Model pages** — per-machine reference pages for each early ThinkPad and IBM portable (machine types under `web/templates/parts/`), covering specs, history, and notable details.
- **Document library** — a searchable index of original IBM service manuals, hardware maintenance guides, brochures, and reference material (`web/templates/library.html`, backed by `web/data/library_documents.json` and PDFs under `web/static/pdf/`).
- **Parts imagery** — photos and scans of the hardware under `web/static/parts/img/`.

## Project layout

- `web/` — the Python web app (Google App Engine, see `app.yaml`) that serves the site.
  - `main.py` — application entry point.
  - `templates/` — HTML templates (`index.html`, `about.html`, `library.html`, per-model pages under `parts/`).
  - `static/` — CSS, JavaScript, images, and PDFs served to the browser.
  - `data/` — JSON data driving the library index.
- `tools/` — helper scripts for extracting and processing source documents.
- `parts.md` — working notes on the model lineup.

## Running locally

From the `web/` directory:

```powershell
pip install -r requirements.txt
python main.py
```

Then open the printed local URL in a browser.

