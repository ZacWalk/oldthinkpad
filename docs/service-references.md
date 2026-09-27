# Service references

Every machine page under [web/templates/parts/](../web/templates/parts/) is generated. Nothing in those files, in the drawings under `web/static/images/parts/` or in the lookup indexes is edited by hand: change an input and regenerate.

Set up once (after `.\dd.ps1 run` has created `.venv`):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Then:

```powershell
.\dd.ps1 gen                                     # golden.csv, then every page
.\.venv\Scripts\python.exe -m tools.partsgen      # every page, drawings and lookups
.\.venv\Scripts\python.exe -m tools.partsgen 2630 # one page (drawings rewritten, lookups untouched)
```

A full run takes a few minutes and deletes drawings that are no longer used.

## Inputs

| Input | Provides |
| --- | --- |
| [golden.csv](../golden.csv) | The specifications table and IBM model codes. Built by [build_golden.py](../tools/build_golden.py) from the MacDat survey, IBM's export records and the cited [corrections](../golden-corrections.csv) and [extras](../golden-extras.csv). |
| [Source map](../tools/partsgen/sources.py) | Which manual chapters, PSREF sheets and related PDFs make up each page. |
| [The PDF library](../web/static/pdf/) | Text, tables and vector drawings. The HMMs are SCRIPT/VS output with a real text layer. |
| [Machine catalogue](../web/main.py) | Page name, family and years (`MACHINES`). |
| [3D models](../web/data/models/) | The interactive model in the page header. |
| [Library metadata](../web/data/library_documents.json) | Document titles and the brochures listed under source documents. |

## What a page contains

1. The name and machine type with **Start here** beneath them: links into the checkout, power, error code, password, location, removal and parts sections, in two columns, then a **Find a section** box. The 3D model sits alongside, with its controls as icons in its bottom-right corner.
2. **Specifications** by variant and the IBM model codes. Rows from `golden.csv` are automatically enriched with missing fields and manual-only details (such as Infrared, AC adapter, Keyboard, DSP/ESS audio and video card features) from each manual's `Product Overview` tables—or built directly from those tables when `golden.csv` has no rows—and the redundant spec-only `Product Overview` sections are removed from the manual body (while preserving non-spec child sections like `Fn Key Combinations` and `Status Indicators`).
3. **Source documents** as rows of links: the service manuals (the chapters used, with their PDF pages, and related editions), other documents such as brochures, and IBM's PSREF sheets. A sheet opens over the page.
4. Each manual part, in IBM's order, with one section per PDF bookmark. Each section links to its source page.

Every block uses the full width of the page; running text keeps a readable line length. There is no contents list: Find a section searches the headings (sections, minor headings and run-in titles) in a popup as you type, Enter or a click goes to the match, and a code or FRU number also offers the error-code and FRU lookups. [reference.js](../web/static/js/reference.js) builds the popup from the page itself, so it needs no generated index; without JavaScript the box stays hidden.

For search engines, the page's head carries JSON-LD written from the same facts: a `TechArticle` with the page's headline and description, about the machine, credited to `SITE_AUTHOR` in [web/main.py](../web/main.py) (the Person that zacwalk.com defines) and based on the manuals the page is built from, plus its breadcrumbs.

## How the generator reads a manual

- [pdf.py](../tools/partsgen/pdf.py) extracts styled text spans, maps the BookMaster and Symbol fonts' private glyphs (callout markers such as `.1/`, bullets, ®, ™), drops the running footer and maps printed page numbers to PDF pages for cross-references.
- [layout.py](../tools/partsgen/layout.py) splits a page into text rows and regions: ruled tables, framed boxes ("When Replacing"), vector figures with their labels, and step flowcharts (bold boxed step numbers with Yes/No branches).
- [blocks.py](../tools/partsgen/blocks.py) builds paragraphs, nested lists, notes, callout keys, tables and parts tables from indentation. Odd and even pages have mirrored margins, which are removed before comparing indents. Line-end hyphenation is undone only when the manual itself prints the joined word. A part number that drifts a line from its description is paired with the description written just before it in the content stream.
- [manual.py](../tools/partsgen/manual.py) matches PDF bookmarks to headings and nests the sections. In a chapter shared by several machine types, a section titled for other models is left out, at the top two levels only.
- [svg.py](../tools/partsgen/svg.py) writes figures from the PDF vectors as light line art on the site's dark background without fixed PDF-point `width`/`height` attributes so they scale sharply at any zoom level. [flow.py](../tools/partsgen/flow.py) parses IBM Maintenance Analysis Procedure (MAP) step flowcharts into structured decision trees (preserving embedded step diagrams and the original flowchart as a fallback/archival view). [render.py](../tools/partsgen/render.py) and [page.py](../tools/partsgen/page.py) write the HTML, pairing diagrams and their numbered parts tables, screw/pinout tables, and callout keys inside the shared `.callout-explorer` two-pane control; [lookups.py](../tools/partsgen/lookups.py) writes `web/data/fru_index.csv` and `web/data/post_codes.csv` for the FRU and error-code lookups. [reference.js](../web/static/js/reference.js) progressively enhances diagrams with true-vector `viewBox` pan/zoom, full-screen inspection, view tabs for multi-diagram sections, and bidirectional callout highlighting between diagrams and tables/legends, and enhances parsed flowcharts into a guided step-by-step troubleshooter.

### Drawings and their numbers

- Many IBM drawings outline their callout numbers as shapes, leaving no text to find. `render.py` lists the numbers that are text in each figure's `data-callouts`, and only those become buttons in the parts table or key; the rest stay plain numbers.
- Neighbouring numbers can share one text node ("2 3"). `_drawn_callouts` in `render.py` and `calloutLabels` in `reference.js` split labels by the same rule, so change them together.
- In a flowchart, "Go to", "Return to" and "Continue with" a step all become links to it.

## Where a change belongs

| Change | Edit |
| --- | --- |
| A specification value | `golden-corrections.csv` or `golden-extras.csv`, with the page that proves it; then `.\dd.ps1 gen`. |
| A new manual, or a chapter for an existing machine | Add the PDF and its `library_documents.json` entry, then a `Part` in `sources.py`. |
| A new machine | Add it to `MACHINES` in `web/main.py` and `SOURCES` in `sources.py`. |
| Wrong structure on a page | Fix the rule in the generator module above, then check the other manuals that share the pattern. |
| Front or back matter to leave out | `SKIP` in `sources.py`. |

Where two editions of a manual cover the same machines, the newest is used and the older one is listed as related. The ThinkPad 240 and 730T/TE have no maintenance manual in the library, so their pages hold specifications and PSREF sheets only.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s web\tests -t .
```

After a change, compare a few regenerated sections with their PDF pages, especially drawings with callouts, tables that continue across pages and parts lists.
