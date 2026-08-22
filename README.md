# OldThinkPad

Live at [oldthinkpad.com](https://oldthinkpad.com).

![oldthinkpad.com](screenshot.png)

A website dedicated to vintage IBM ThinkPad laptops and the earliest IBM portables — a field guide spanning the PS/2 L40 SX in 1991 (the laptop that immediately predates the ThinkPad), through the original ThinkPad 700C in 1992, all the way to the 770 / 770Z at the end of the ’90s. The machines with magnesium roll cages, seven-row keyboards, the little red nub, latches that click, and service manuals that read like love letters to repairability.

## What's on the site

- **Machine references** — per-machine service references for each early ThinkPad and IBM portable (machine types under `web/templates/parts/`), covering specifications, checkout procedures, error codes, removals and parts lists. The catalogue is defined as `MACHINES` in `web/main.py`; each name must match its reference page's `<h1>`.
- **Document library** — the original IBM manuals, PSREF specification books, user guides, brochures and advertisements as PDFs (`web/static/pdf/`), described by `web/data/library_documents.json`: title, description, category, page count and the machine references each document covers. An entry with `alias_of` marks a byte-identical copy, which is offered as an alternative download of that document instead of being listed twice. Keep the category names `Hardware Maintenance Manuals`, `Reference` and `Marketing Materials`: `tools/reconcile_parts/crossref.py` ranks documents by them.
- **Parts imagery** — the catalogue and parts headers show the named 3D reconstruction. Drag the machine in a parts header, use the rotation buttons, or fold the 701's keyboard without leaving the page. The still render works without WebGL or JavaScript. Original service diagrams and parts illustrations remain in the document below.
- **3D workbench** — rotate every catalogue family, from the PS/2 portables to the keyboardless pen tablets. Try the 701's butterfly keyboard, the 760's tilting deck or a pen convertible's reversing display.

The home catalogue starts with a lookup by model name or the four-digit machine
type on the identification label. The catalogue and the library filter as you type, and accept a
`?q=` search in the address (for example `/library?q=770`). Without JavaScript
every machine and document is listed and the search box is hidden.

The dark, red-accented layout keeps navigation available on small screens and
supports keyboard navigation, visible focus indicators, a skip link and reduced
motion. Reference-page contents collapse on mobile and can be searched by section
name; filtering never hides the reference text itself. Wide tables and captured
text scroll within the document rather than widening the page, with keyboard
access when scrolling is needed. The reference content and links remain usable
without JavaScript.

`/sitemap.xml` lists every page and PDF, dated by the modification time of the
files behind it (dates that look wrong, such as ones reset by a deployment, are
left out), and `/robots.txt` keeps crawlers out of the `/api/` model data.
Selected mirrored PDFs and byte-identical download aliases declare canonical
URLs through static-response `Link` headers in `web/app.yaml`; downloads and
PDF page-fragment links remain unchanged.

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
    - `css/`, `js/`, `images/` — site styling, scripts, rendered portraits and service illustrations.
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

## Validating the site

With the application and development dependencies installed, run the rendered-page
regressions and the source-reference verifier from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s web\tests -v
.\.venv\Scripts\python.exe -m tools.reconcile_parts.verify
```

The tests cover every HTML template, successful and 404 routes, page landmarks,
descriptive page and social titles, canonical URLs, duplicate IDs, local links
and assets, image/control labels, all machine and library links, and the
reference table of contents.
They also check that the home catalogue matches the reference pages, that every
PDF is linked from the library and fully described in `library_documents.json`,
that images reserve their space, and that the sitemap, robots file and icons
are complete, and that the 3D model specs agree with the service references.
The verifier also checks body links inside the current document wrapper and
duplicate group IDs, not just article IDs. The tool tests cover the FRU-list
converter, the alt-text applier, chapter-aware source links, restructuring
idempotency, the defect scanner's handling of merged cells and the overview
normalisation.

Regenerating a product overview reuses its existing group instead of adding
duplicate wrappers; ambiguous groups are rejected before anything is written.
The contents and start-here generators retain semantic navigation headings.

After changing the shared styles or scripts, also check the home catalog, library
search, reference contents and 3D workbench in a browser at desktop and narrow
mobile widths. Check keyboard-only use, empty searches, reduced motion, disabled
JavaScript and the workbench's loading/error feedback. Shared styles live in
`web/static/css/thinkpad.css`; main-page styles live in `web/static/css/pages.css`.
Reference navigation is progressively enhanced by `web/static/js/reference.js`.

## The 3D workbench models

`/models?mt=2620&variant=360pe`, for example, opens the 360PE. Each of the
21 [family specs](web/data/models/) names the configuration pictured on the site
first. The 92 configurations are **not 92 independently measured cases**:
variants share tooling where appropriate. Specs link to photographs, exploded
views and IBM manuals, supplemented by museum records and restoration images.
Assembled exteriors are approximate; removal controls appear only for rigs
with a documented order.

To update the catalogue art, use the project environment and a local Chromium,
Chrome or Edge browser (`CHROME_BIN` overrides discovery). From the repository root:

```powershell
.\.venv\Scripts\python.exe -m tools.render_models --check  # render all configurations and check their geometry
.\.venv\Scripts\python.exe -m tools.render_models          # publish all portraits, or append MTs
.\.venv\Scripts\python.exe -m tools.render_models --brand  # 701C transparent master, web sizes and social preview
```

The [renderer](tools/render_models.py) uses the workbench's geometry, lights
and camera against a charcoal backdrop. It writes 360×240 and 720×480 WebPs to [images/models](web/static/images/models/)
and refreshes each parts-header figure inside the service document's single
Jinja raw block. Visitors do not need WebGL or JavaScript to see these images.
`--cutout OUTPUT.png` with one machine type writes a 1600×1200 transparent PNG without the backdrop or ground shadow. The 701C uses a separate, nearly frontal branding pose so both keyboard wings read at small sizes. After `--brand`, run the portfolio’s `tools\sync_site_cards.ps1` to vendor its 320px WebP into the other sites.
The rebuilt exteriors use [MacDat’s IBM galleries](https://www.macdat.net/laptops/ibm_home.php) as visual references, not textures. Per-family source notes distinguish the photographed variant from the one pictured in the catalogue.
The [Sapper archive’s 700C](https://richardsapperdesign.com/products/thinkpad-700c/) shows how the diagonal rear joint closes around the fixed indicators. Keycaps have separate dished or convex surfaces, batched by keyboard plate. Their profiles vary without raising the tops into the lid or the 701’s sliding shelf.
The [model tests](web/tests/test_models.py) check configuration coverage, source
links and the detailed rigs against the Locations legends and measured placements.
The [geometry checks](tools/model_checks.js) distinguish early and late cases,
check that fixed indicator banks clear the closed display, and verify that a folded
pen screen faces up. For the [L40 SX](web/data/models/8543.json), they also check
the 84-key sloping keyboard and the open sightline between its display arms.
A shared chapter title is not evidence of identical casework:
use the figure for the pictured configuration. Exploded views establish which
assembly carries a feature, not its precise dimensions.

Feature `u`/`v` coordinates follow the HMM drawings. On the front, rear, left
and right faces, `u` runs left to right **as that face is seen from outside**
(so rear to front on the left face, front to rear on the right face, and right
to left across the machine on the rear face) and `v` runs bottom to top, which
lets a value be read straight off the elevation. On `top` and `bottom`, `u` runs
from machine-left to machine-right and `v` from rear to front (an underside view
with the rear at the top therefore reverses horizontal order); `keyboard` places a feature on the
keyboard unit so it moves with it; `shelf` and `hinge-bar` attach it to the
keyboard shelf or its rail. Lid features use `u` from left to right as seen
from the specified face (bezel or back) and `v` up from the hinge, or with
`"face": "top"` sit on the lid's top edge. A feature
that names a removable `part` travels with it during disassembly.
`legends` maps each view to the section holding its drawing,
and each feature's `placement` records where its position came from:
`diagram` (callout markers in an elevation, via `placements.py`), `drawing`
(read from the HMM drawings), `photo`, `replica` (measured from a replica case) or
`estimated`. The vector drawings in the PDFs are much sharper than the page
images when reading positions.

Machines that do not fit the default notebook shape describe the difference in
their spec rather than in code. The 701C (`2630.json`) is the example: a flat
20 mm base (`wellDepth: 0`) carries the keyboard and a keyboard shelf
(`deck.topCover.shelf`), and the lid closes over both. Its `skirt` stands proud
of the bezel, `knuckles` and `hinge` place the hinge axis as the side
elevations show it, and `maxAngle` stops the lid where it would meet the base.
Row widths and the stepped `split` are in key-pitch units; negative widths are
gaps and consume no printed legend. Following [IBM's TrackWrite patent, figures
2–3](https://patents.google.com/patent/US5543787A/en), both plates first slide
out sideways; only the right plate then moves toward the typist. Closing the lid
reverses that path. The left plate carries the TrackPoint and both click buttons.
Travel distances and cam timing are approximations, checked against the case,
shelf and knuckle clearances rather than claimed as factory measurements.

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

### Markup conventions for part pages

Every part page uses one vocabulary, styled in `thinkpad.css` under "Shared
vocabulary for the transcribed reference content". Keep new or repaired content
to it:

- One `<div class="page-body">` per article, in the manual's reading order;
  sub-headings are `<h4>`/`<h5>`.
- Notes and warnings are `class="callout callout-note"` (Note, Reminder),
  `callout-caution` (Attention, Caution, Warning) or `callout-danger` (DANGER),
  keeping IBM's label in `<strong>`. A callout holding lists is a `<div>`.
- Procedures are real `<ol>`/`<ul>` lists; FRU/action cells hold an `<ol>`
  even for one action, because the manuals number them ("1. System Board").
- Keys are `<kbd>`, on-screen text is `<code>`, and cross-references are links
  to the section id without quote marks.
- Every table has a `<thead>`, sits in `<div class="table-scroll">` and uses
  `class="data-table"`; merged cells use `rowspan`/`colspan`.
- Images keep their `<img>` tags as written by `image_alt.py`; a drawing with a
  caption is a `<figure class="doc-figure">`.

The part pages are transcriptions of IBM's manuals: fix markup and capture
errors freely, but keep IBM's wording and never guess a value - check the page
linked from the article's "Source" line.

### FRU/action lists

The capture kept the manuals' "1. … 2. …" numbering as text in table cells and
spilled some sequences into extra rows. `fru_tables.py` turns those cells into
`<ol>` lists, merges numbered continuation rows, unwraps bold table headers,
drops quote marks inside internal link text and restores the space after bold
labels such as "NOTE:". It is idempotent and leaves `<pre>` blocks and the
generated overview alone; anything it cannot settle by rule is listed:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.fru_tables --skipped
.\.venv\Scripts\python.exe -m tools.reconcile_parts.fru_tables --apply
```

### Image alt text

`tools/image_alt.json` holds reviewed alt text for every image on the part
pages, each with a kind: `figure` (keeps its click-to-enlarge link), `icon` (a
small glyph shown inline, without a zoom link, as `class="icon"`) or
`decorative` (`alt=""`). `image_alt.py` applies it and adds each image's
intrinsic `width`/`height`; it reports any image missing from the map:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.image_alt
.\.venv\Scripts\python.exe -m tools.reconcile_parts.image_alt --apply
```

Add an entry to the map before using a new image on a part page.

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
  Always follow it with `verify.py`. The omnibus volumes repeat each heading
  once per machine chapter, so a section only links into its own machine's
  chapter (found from the bookmark titles) or a shared one such as "Common
  Devices Checkout", never another machine's. The generated Product Overview
  gets no source link.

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

`defects.py` measures tables on their grid, counting `rowspan` and `colspan`, so
a deliberately merged cell is not reported as a ragged row.

The per-instance repairs in `tools/repair_worklist.json` - shredded icon and
status tables, `<pre>` data tables and ASCII flowcharts - have all been worked
against the manual pages each row names, and the scanner now finds no defects.
One known gap remains: the ECA007 LCD pixel-policy FRU table on 2635 is in none
of the PDFs, so the page says so and points to the TFT LCD FRU lists instead.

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
  Ranked hardest when the whole group is empty, as 9548's `group-triage` was
  until its checkouts were restored from the 770 manual.
- `stub` - the section exists but is far below what its peers carry, as 8543's
  General Checkout was at 122 characters ("Step 005 : Step 007 :") before it was
  restored from tpvol1.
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
records; the 21 pages render 90 of its variants, including the second machine
type of the pages that cover two (9546/9547, 9548/9549, 8533/8551).
`tools/build_golden.py` rebuilds it and normalises every value - units ("133
MHz"), counts ("1 × 144-pin slot"), phrasing and port order - and drops the
survey's guesses ("I think so", "Unknown"). `specs.py` renders it as chipset,
bus, memory type and ceiling, CMOS RAM, panel, battery chemistry, power
connector, PC Card slots, ports and BIOS, plus a collapsed table mapping IBM's
model codes onto the variants:

```powershell
.\.venv\Scripts\python.exe -m tools.reconcile_parts.specs --report
.\.venv\Scripts\python.exe -m tools.reconcile_parts.specs --apply
```

One matrix is emitted per page - specs down the side, variants across the top,
runs of identical values merged - and where the merged sources disagree the
conflict is printed instead of being silently resolved (none are open: the
730T/730TE CPU speeds were settled from the PSREF).

`--apply` rewrites only the overview article, keeping its indentation and any
source line, so it needs no follow-up beyond `verify`.

### golden-corrections.csv

Values the survey or IBM's records got wrong are corrected in
`golden-corrections.csv`, one row per field with the old value, the new value
and the manual page that settles it (41 rows, e.g. the 560X's November 1997
release from the PSREF). If the survey later changes a corrected value, the
correction is reported as stale instead of being applied.

### golden-extras.csv

Bus architecture and CMOS RAM size are recorded by neither the specification
survey nor the IBM export report. They were lifted off the captured manual
tables before those were deleted and curated into `golden-extras.csv`, one row
per variant with the page each value came from in an `evidence` column. 69
variants are covered; the rest are blank because no page evidenced them, and
blank is deliberate - do not guess from the machine's era.

### IBM model codes

`ibm_model_codes` is per-variant but incomplete: a truncated `product_name` in
the IBM report ("THINKPAD" with no model) breaks the variant join for six
machine types. `ibm_type_model_codes` therefore carries the complete per-type
list, repeated identically on every row of that type, and the generator lists
whatever the variants do not account for under "Variant not recorded" rather
than dropping it. Attribution: 1135 of the 1307 codes shown; the shortfall is
concentrated in 9545 (45 of 169) and 9546/9547 (211 of 252). IBM's export spells
some codes with a letter O where IBM's own documents print a zero (2640-B0U);
`build_golden.py` corrects them.

## Deploying

```powershell
.\dd.ps1 deploy
```

Deploys `web/app.yaml` to GCP project `oldthinkpad` via `gcloud app deploy`.
