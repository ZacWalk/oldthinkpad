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

## Reconciling parts content with the PDF library

The templates under `web/templates/parts/` were captured from IBM's support
knowledge base; the PDFs under `web/static/pdf/` are a separate corpus about the
same machines. This pipeline cross-references the two and narrows the content
that genuinely needs human or model review. Run the phases in order:

```powershell
# A. per-page text + bookmarks for all 58 PDFs -> tools/pdf_page_index.json
.\.venv\Scripts\python.exe -m tools.reconcile_parts.pdf_index

# B. cross-page divergence report (detection only - it never rewrites)
.\.venv\Scripts\python.exe -m tools.reconcile_parts.consensus

# C. check contested values and FRU numbers against the manuals
.\.venv\Scripts\python.exe -m tools.reconcile_parts.corroborate --json

# D. MT -> PDF links, plus per-section deep links into the manuals
.\.venv\Scripts\python.exe -m tools.reconcile_parts.crossref --write --inject

# E. section-scoped review packets for what A-D could not settle
.\.venv\Scripts\python.exe -m tools.reconcile_parts.review_queue --write
```

Notes:

- `pdf_index.py` writes a 6 MB derived artifact that is gitignored - rebuild it
  rather than committing it. `820_hmm.pdf` has no text layer and needs OCR.
- `consensus.py` deliberately has no `--apply`. Majority voting across the 821
  repeated sections only ever surfaced punctuation noise plus real per-machine
  differences, so auto-correction would damage the content.
- `crossref.py --inject` rewrites the `mt-source` links in the part templates and
  is idempotent - existing links are stripped before new ones are written.
  Always follow it with `verify.py`.

## Restructuring the part pages

The captured pages put 74% of their content into four `group-addl-*` catch-alls
and listed only one link per group, leaving 831 of 1079 sections (77%) with no
way to reach them. These tools rebuild the page structure for readers:

```powershell
# analysis only - inventory, proposed groups, and the checkout hierarchy
.\.venv\Scripts\python.exe -m tools.reconcile_parts.structure
.\.venv\Scripts\python.exe -m tools.reconcile_parts.structure --moves --checkouts

# rewrite groups + full table of contents, then re-add links and the triage panel
.\.venv\Scripts\python.exe -m tools.reconcile_parts.restructure --dry-run
.\.venv\Scripts\python.exe -m tools.reconcile_parts.restructure --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.crossref --write --inject
.\.venv\Scripts\python.exe -m tools.reconcile_parts.intro --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.verify
```

Run those four in that order: `restructure` classifies each section using the
group it came from, so it must run against the original grouping, and both
`crossref --inject` and `intro --apply` re-emit content that `restructure`
rewrites. All four are idempotent and every artifact is regenerable - if a run
goes wrong, `git checkout -- web/templates/parts/` and start again.

`restructure.py` moves article source byte-for-byte and never re-indents, because
`<pre>` blocks in these pages render whitespace literally.

## Repairing capture artefacts

The original capture flattened tables and flowcharts from the service manuals
into dashes, `+---+` elbows and one-row fragment tables. `defects.py` finds them;
`repair.py` fixes only the ones a rule can settle safely.

```powershell
# what is left, and which manual page can settle each one
.\.venv\Scripts\python.exe -m tools.reconcile_parts.defects
.\.venv\Scripts\python.exe -m tools.reconcile_parts.defects --worklist
.\.venv\Scripts\python.exe -m tools.reconcile_parts.defects --page 2620

# safe deterministic repairs - always report first, then --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.repair dash-rules
.\.venv\Scripts\python.exe -m tools.reconcile_parts.repair dash-rules --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.repair ascii-elbows --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.repair nbsp-runs --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.repair wrap-tables --apply
.\.venv\Scripts\python.exe -m tools.reconcile_parts.verify
```

`nbsp-runs` and `wrap-tables` are layout fixes, not cosmetics: runs of
non-breaking spaces cannot line-break, and some captured tables are 37 cells
wide, so both used to widen the page itself instead of scrolling within it.

The remaining defects in `tools/repair_worklist.json` need per-instance judgement
and are deliberately not scripted - the icon/status tables were shredded one row
per block and on some pages the images no longer line up with their labels, so a
blanket realignment would invent data. Each row carries the manual page to check
against. Two known unrecoverable spots: the ECA007 LCD pixel-policy FRU table on
2635 survives as two empty box borders, and 2619's TV Tuner section was damaged
by an earlier conversion pass (9 tables, no icons, labels off by one) - 2620
holds the intact copy.

## The common page model

All 21 pages are re-emissions of the same IBM Hardware Maintenance Manual
skeleton, so the corpus defines its own expected shape. `sectionmodel.py`
derives it empirically - 40 sections recur on 8 or more pages - and measures
each page against it:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.sectionmodel --model
.\.venv\Scripts\python.exe -m tools.reconcile_parts.sectionmodel --page 8543
.\.venv\Scripts\python.exe -m tools.reconcile_parts.sectionmodel --plan
```

It reports two actionable gap kinds and one to ignore:

- `missing` - a near-universal section (14+ pages) absent from this machine.
  Ranked hardest when the whole group is empty, e.g. 9548 has nothing at all in
  `group-triage`.
- `stub` - the section exists but is far below what its peers carry, e.g.
  8543's General Checkout is 122 chars against a peer median of 2050 and its
  body is only the words "Step 005 : Step 007 :".
- `optional-absent` - a section most pages lack. A machine without a TV tuner
  is not incomplete, so these are recorded and deprioritised.

Before trusting a `missing` result, note that the corpus spans several manual
generations that named the same role differently - "Checkout Guide" is "General
Checkout", "Loading the Diagnostics" is "How to Run the Diagnostics". Those
live in `SECTION_ALIASES`; add to it rather than treating a rename as a gap.

Work a gap by taking the richest sibling copy as the structural template and
the manual page named in the report as the content authority.

## Product Overview from golden.csv

Every machine page carries exactly one derived overview section. It replaced
three overlapping ones - a generated "Hardware Specifications" matrix, a
generated "Models and Specifications" table and the captured "Product Overview"
tables. The captured tables were cross-contaminated (2603 carried the L40 SX's
table; 2619, 2620 and 9545 all carried the same 355x/360x/370C/750x tables), so
consolidating removed the duplication and the wrong data in one move. The
authored prose that introduced them now lives in each page's header blurb.

`golden.csv` merges a teardown-level specification survey with IBM's product
records and covers all 21 machine types (78 variants). `specs.py` renders it as
chipset, bus, memory type and ceiling, CMOS RAM, panel, battery chemistry, power
connector, PC Card slots, ports and BIOS, plus a collapsed table mapping IBM's
model codes onto the variants:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.specs --report
.\.venv\Scripts\python.exe -m tools.reconcile_parts.specs --apply
```

One matrix is emitted per page - specs down the side, variants across the top,
runs of identical values merged - and where the merged sources disagree the
conflict is printed instead of being silently resolved (two rows currently: the
730T/730TE CPU speed).

`--apply` rewrites the section, so follow it with `restructure --apply`,
`crossref --write --inject`, `intro --apply` and `verify`, exactly as when adding
any other section.

### golden-extras.csv

Bus architecture and CMOS RAM size are recorded by neither the specification
survey nor the IBM export report. They were lifted off the captured manual
tables before those were deleted and curated into `golden-extras.csv`, one row
per variant with the page each value came from in an `evidence` column. 61 of
200 variants are covered; the rest are blank because no page evidenced them, and
blank is deliberate - do not guess from the machine's era.

### IBM model codes

`ibm_model_codes` is per-variant but incomplete: a truncated `product_name` in
the IBM report ("THINKPAD" with no model) breaks the variant join for six
machine types. `ibm_type_model_codes` therefore carries the complete per-type
list, repeated identically on every row of that type, and the generator lists
whatever the variants do not account for under "Variant not recorded" rather
than dropping it. Attribution: 785 of 1098 codes; the shortfall is concentrated
in 9545 (45 of 169), 2626 (106 of 218) and 2609 (32 of 83).

## Deploying

```powershell
.\dd.ps1 deploy
```

Deploys `web/app.yaml` to GCP project `oldthinkpad` via `gcloud app deploy`.

