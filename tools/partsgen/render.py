"""Render machine reference pages: Jinja templates under web/templates/parts/.

Figures are written once as SVG files under web/static/images/parts/<pdf>/;
step flowcharts are inlined so their text stays searchable. Cross-references
("“Memory Checkout” on page 26", "Battery Pack (1020)") link to the section on
the page when it is there and to the PDF page otherwise.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import re

from . import blocks as B
from . import svg
from .manual import ManualPart, Section, norm, slug

ROOT = Path(__file__).resolve().parents[2]
ART_DIR = ROOT / "web" / "static" / "images" / "parts"
ART_URL = "/static/images/parts"
SCALE = 1.5  # CSS pixels per PDF point for drawings

QUOTED = re.compile(r"“(?P<title>[^”<]{2,160})”(?P<mid>(?:\s|<[^>]+>)*on(?:\s|<[^>]+>)+page(?:\s|<[^>]+>)+)"
                    r"(?P<num>\d{1,3})\b")
PAGE_REF = re.compile(r"\b(?P<word>[Pp]age)(?P<sp>\s+)(?P<num>\d{1,3})\b")
REMOVAL_REF = re.compile(r"\((?P<num>[1-9]\d{3})\)")
PART_REF = re.compile(r"\b(?P<lead>P/N:?\s+|[Pp]art [Nn]umber\s+)(?P<num>\d{2}[A-Z]\d{4}|\d{7})\b")
TAG = re.compile(r"(<[^>]+>)")


def pdf_url(filename: str, page: int | None = None) -> str:
    return f"/static/pdf/{filename}" + (f"#page={page}" if page else "")


class Art:
    """SVG drawings written during this run; machines that share a chapter share files."""

    def __init__(self) -> None:
        self.written: dict[str, tuple[float, float]] = {}

    def figure(self, figure: B.Figure, title: str) -> tuple[str, float, float]:
        region = figure.region
        key = f"{region.page.document.key}/p{region.page.number:03d}-{region.index}.svg"
        if key not in self.written:
            path = ART_DIR / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(svg.render(region.rect, region.drawings, region.spans, title=title),
                            encoding="utf-8", newline="\n")
            self.written[key] = (region.rect.width + 4, region.rect.height + 4)
        width, height = self.written[key]
        return f"{ART_URL}/{key}", width, height

    def sheet(self, page) -> tuple[str, float, float]:
        """A whole page (a PSREF sheet) as one drawing."""
        key = f"{page.document.key}/p{page.number:03d}.svg"
        if key not in self.written:
            path = ART_DIR / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(svg.render(page.rect, page.drawings, page.spans + page.footer_spans, pad=0),
                            encoding="utf-8", newline="\n")
            self.written[key] = (page.rect.width, page.rect.height)
        width, height = self.written[key]
        return f"{ART_URL}/{key}", width, height


class Context:
    """Anchors and cross-reference targets for one machine page."""

    def __init__(self, parts: list[ManualPart], art: Art):
        self.parts = parts
        self.art = art
        self.part: ManualPart | None = None
        self.titles: list[str] = []
        self.anchors: set[str] = {"specifications", "documents", "start-here", "psref"}
        self.targets: list[tuple[ManualPart, str, str, int, int]] = []  # part, title, anchor, first, last
        for part in parts:
            for section in part.walk():
                section.anchor = self.unique(part.part.prefix + slug(section.title))
                self.targets.append((part, section.title, section.anchor, section.page,
                                     max(section.last_page, section.page)))
                for block in _flatten(section.blocks):
                    title = _run_in_title(block, part.doc.body_size) if isinstance(block, B.Para) else None
                    if isinstance(block, B.Heading):
                        title = block.text
                    if title:
                        block.anchor = self.unique(part.part.prefix + slug(title))
                        self.targets.append((part, title, block.anchor, block.page, block.page))

    def unique(self, base: str) -> str:
        anchor, n = base, 2
        while anchor in self.anchors:
            anchor, n = f"{base}-{n}", n + 1
        self.anchors.add(anchor)
        return anchor

    def resolve(self, title: str | None, printed: int) -> str | None:
        doc = self.part.doc
        physical = doc.physical(printed)
        same = [t for t in self.targets if t[0].doc is doc]
        if title:
            want = norm(title)
            hits = [t for t in same if norm(t[1]) == want
                    or (len(want) >= 8 and (norm(t[1]).startswith(want) or want.startswith(norm(t[1]))))]
            if hits:
                if physical:
                    hits.sort(key=lambda t: 0 if t[3] - 1 <= physical <= t[4] + 1 else 1)
                return "#" + hits[0][2]
        if physical:
            if not title:
                inside = [t for t in same if t[3] <= physical <= t[4]]
                if inside:
                    return "#" + max(inside, key=lambda t: t[3])[2]
            return pdf_url(doc.filename, physical)
        return None

    def removal(self, number: str) -> str | None:
        for part, title, anchor, *_ in self.targets:
            if part is self.part and title.startswith(number + " "):
                return "#" + anchor
        return None

    def link(self, html: str) -> str:
        def quoted(m: re.Match) -> str:
            href = self.resolve(m["title"], int(m["num"]))
            if not href:
                return m[0]
            if "<" not in m["mid"]:
                return f'{_a(href)}“{m["title"]}”{m["mid"]}{m["num"]}</a>'
            return f'{_a(href)}“{m["title"]}”</a>{m["mid"]}<span>{m["num"]}</span>'
        html = QUOTED.sub(quoted, html)
        out, depth = [], 0
        for token in TAG.split(html):
            if token.startswith("<"):
                if token.startswith("<a "):
                    depth += 1
                elif token == "</a>":
                    depth -= 1
                out.append(token)
            elif depth or not token:
                out.append(token)
            else:
                def page(m: re.Match) -> str:
                    href = self.resolve(None, int(m["num"]))
                    return f'{_a(href)}{m["word"]}{m["sp"]}{m["num"]}</a>' if href else m[0]

                def removal(m: re.Match) -> str:
                    href = self.removal(m["num"])
                    return f'({_a(href)}{m["num"]}</a>)' if href else m[0]

                def part(m: re.Match) -> str:
                    return f'{m["lead"]}{fru_link(m["num"])}'
                out.append(PART_REF.sub(part, REMOVAL_REF.sub(removal, PAGE_REF.sub(page, token))))
        return "".join(out)


def fru_link(number: str) -> str:
    return f'<a class="fru" href="/fru?q={number}">{number}</a>'


def _a(href: str) -> str:
    if href.startswith("#"):
        return f'<a href="{href}">'
    return f'<a href="{href}" target="_blank" rel="noopener">'


def _flatten(blocks: list):
    """Blocks in reading order, including those inside lists, notes and boxes."""
    for block in blocks:
        yield block
        if isinstance(block, B.ListBlock):
            for item in block.items:
                yield from _flatten(item.blocks)
        elif isinstance(block, (B.Note, B.Box)):
            yield from _flatten(block.blocks)


def _run_in_title(para: B.Para, body: float) -> str | None:
    """A procedure title set in larger bold type at the start of its paragraph."""
    if para.size < body + 1.5 or not para.runs or not para.runs[0].bold:
        return None
    m = re.match(r"\s*([^:]{3,60}):", B.plain(para.runs))
    return m[1].strip() if m and len(m[1]) <= len(para.runs[0].text) + 1 else None


# -- inline text -------------------------------------------------------------
def runs_html(runs: list[B.Run]) -> str:
    out = []
    for run in runs:
        if run.callout:
            out.append(f'<span class="callout-num">{escape(run.callout)}</span>')
            continue
        text = escape(run.text, quote=False)
        core = text.strip()
        if not core:
            out.append(text)
            continue
        lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        if run.bold:
            core = f"<strong>{core}</strong>"
        if run.italic:
            core = f"<em>{core}</em>"
        out.append(lead + core + trail)
    return re.sub(r"\s+", " ", "".join(out)).strip()


# -- blocks ------------------------------------------------------------------
def _merge_tables(blocks: list) -> list:
    """Rejoin a table that IBM continued on the next page."""
    out: list = []
    for block in blocks:
        prev = out[-1] if out else None
        if isinstance(block, B.Table) and isinstance(prev, B.Table) and block.columns == prev.columns \
                and block.page == prev.page + 1:
            rows = block.rows
            if block.header_rows and prev.header_rows and \
                    _row_text(block.rows[0]) == _row_text(prev.rows[0]):
                rows = rows[1:]
            prev.rows.extend(rows)
            prev.page = block.page  # a third page can continue it again
            continue
        out.append(block)
    return out


def _row_text(row: list[B.Cell]) -> str:
    return "|".join(B.plain(b.runs) for c in row for b in c.blocks if isinstance(b, B.Para))


def render_blocks(blocks: list, ctx: Context, level: int) -> str:
    blocks = _merge_tables(blocks)
    out: list[str] = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if isinstance(block, B.Legend) and isinstance(nxt, B.Figure):
            out.append(_figure_with_legend(nxt, block, ctx))
            i += 2
            continue
        if isinstance(block, B.Figure) and isinstance(nxt, B.Legend):
            out.append(_figure_with_legend(block, nxt, ctx))
            i += 2
            continue
        out.append(render_block(block, ctx, level))
        i += 1
    return "\n".join(x for x in out if x)


def render_block(block, ctx: Context, level: int) -> str:
    if isinstance(block, B.Para):
        html = runs_html(block.runs)
        anchor = f' id="{block.anchor}"' if block.anchor else ""
        return f"<p{anchor}>{ctx.link(html)}</p>" if html else ""
    if isinstance(block, B.Heading):
        tag = f"h{min(6, level)}"
        anchor = f' id="{block.anchor}"' if block.anchor else ""
        return f'<{tag} class="doc-minor"{anchor}>{ctx.link(runs_html(block.runs))}</{tag}>'
    if isinstance(block, B.ListBlock):
        items = "\n".join(f"<li>{_inline_or_blocks(item.blocks, ctx, level)}</li>" for item in block.items)
        if block.ordered:
            kind = ' type="a"' if block.style == "a" else ""
            start = f' start="{block.start}"' if block.start != 1 else ""
            return f"<ol{kind}{start}>\n{items}\n</ol>"
        cls = ' class="dash-list"' if block.style == "dash" else ""
        return f"<ul{cls}>\n{items}\n</ul>"
    if isinstance(block, B.Note):
        label = escape(block.label)
        inner = render_blocks(block.blocks, ctx, level)
        if inner.startswith("<p>"):
            inner = f"<p><strong>{label}:</strong> {inner[3:]}"
        else:
            inner = f"<p><strong>{label}:</strong></p>\n{inner}"
        return f'<div class="callout callout-{block.kind}">\n{inner}\n</div>'
    if isinstance(block, B.Box):
        title = f'<p class="hmm-box-title">{ctx.link(runs_html(block.title))}</p>\n' if block.title else ""
        return f'<div class="hmm-box">\n{title}{render_blocks(block.blocks, ctx, level)}\n</div>'
    if isinstance(block, B.Legend):
        return _legend(block, ctx)
    if isinstance(block, B.Table):
        return _table(block, ctx, level)
    if isinstance(block, B.PartsTable):
        return _parts(block, ctx)
    if isinstance(block, B.Figure):
        return _figure(block, ctx)
    if isinstance(block, B.Flow):
        title = f"Flowchart: {ctx.titles[-1]}" if ctx.titles else "Flowchart"
        region = block.region
        return ('<div class="hmm-flow">'
                f'{svg.render(region.rect, region.drawings, region.spans, title=title)}</div>')
    return ""


def _inline_or_blocks(blocks: list, ctx: Context, level: int) -> str:
    if len(blocks) == 1 and isinstance(blocks[0], B.Para) and not blocks[0].anchor:
        return ctx.link(runs_html(blocks[0].runs))
    return render_blocks(blocks, ctx, level)


def _legend(legend: B.Legend, ctx: Context) -> str:
    items = "\n".join(f'<li><span class="callout-num">{escape(e.callout)}</span> {ctx.link(runs_html(e.runs))}</li>'
                      for e in legend.entries)
    return f'<ol class="callout-legend">\n{items}\n</ol>'


def _figure(figure: B.Figure, ctx: Context, legend: B.Legend | None = None) -> str:
    title = ctx.titles[-1] if ctx.titles else "Service drawing"
    alt = f"Drawing: {title}"
    if legend and legend.entries:
        alt += f", callouts {legend.entries[0].callout} to {legend.entries[-1].callout}"
    src, width, height = ctx.art.figure(figure, alt)
    return (f'<figure class="hmm-figure"><a class="img-full" href="{src}" target="_blank" rel="noopener">'
            f'<img src="{src}" width="{round(width * SCALE)}" height="{round(height * SCALE)}" '
            f'alt="{escape(alt)}" loading="lazy" decoding="async"></a></figure>')


def _figure_with_legend(figure: B.Figure, legend: B.Legend, ctx: Context) -> str:
    return f'<div class="figure-legend">\n{_figure(figure, ctx, legend)}\n{_legend(legend, ctx)}\n</div>'


def _table(table: B.Table, ctx: Context, level: int) -> str:
    rows = []
    for row in table.rows:
        cells = []
        for cell in row:
            tag = "th" if cell.header else "td"
            attrs = f' colspan="{cell.colspan}"' if cell.colspan > 1 else ""
            if cell.header:
                attrs += ' scope="col"'
            text = cell.blocks[0].text if len(cell.blocks) == 1 and isinstance(cell.blocks[0], B.Para) else ""
            content = fru_link(text) if B.FRU.match(text) else _inline_or_blocks(cell.blocks, ctx, level)
            cells.append(f"<{tag}{attrs}>{content}</{tag}>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = "".join(rows[:table.header_rows])
    body = "\n".join(rows[table.header_rows:])
    thead = f"<thead>{head}</thead>" if head else ""
    return f'<div class="table-scroll"><table class="data-table">{thead}<tbody>\n{body}\n</tbody></table></div>'


def _parts(table: B.PartsTable, ctx: Context) -> str:
    columns = max([len(r.frus) for r in table.rows] + [1])
    span = 2 + columns
    fru_head = "".join(f'<th scope="col">FRU no.</th>' for _ in range(columns))
    rows = []
    for row in table.rows:
        text = ctx.link(runs_html(row.runs))
        if row.kind == "group":
            rows.append(f'<tr class="group-row"><th colspan="{span}" scope="colgroup">{text}</th></tr>')
        elif row.kind == "note":
            rows.append(f'<tr class="note-row"><td colspan="{span}">{text}</td></tr>')
        else:
            frus = "".join(f"<td>{fru_link(n)}</td>" for n in row.frus)
            frus += "<td></td>" * (columns - len(row.frus))
            cls = ' class="sub-item"' if row.level else ""
            rows.append(f"<tr{cls}><td>{escape(row.index)}</td><td>{text}</td>{frus}</tr>")
    body = "\n".join(rows)
    return ('<div class="table-scroll"><table class="data-table parts-table"><thead><tr>'
            f'<th scope="col">Index</th><th scope="col">Description</th>{fru_head}</tr></thead>'
            f'<tbody>\n{body}\n</tbody></table></div>')


# -- sections ----------------------------------------------------------------
def render_section(section: Section, ctx: Context) -> str:
    level = min(6, section.depth + 2)
    title = escape(section.title)
    ctx.titles.append(section.title)
    doc = ctx.part.doc
    page = doc.page(section.page)
    printed = page.printed_number
    where = f"page {printed}" if printed else f"PDF page {section.page}"
    source = (f'<p class="mt-source"><a href="{pdf_url(doc.filename, section.page)}" target="_blank" '
              f'rel="noopener">Source: {escape(ctx.part.part.label)}, {where}</a></p>')
    body = render_blocks(section.blocks, ctx, level + 1)
    children = "\n".join(render_section(child, ctx) for child in section.children)
    ctx.titles.pop()
    tag, cls = ("section", "doc-group") if section.depth == 1 else ("article", "doc-section")
    heading = (f'<h{level} class="doc-section-title">{title} <a class="anchor-link" href="#{section.anchor}" '
               f'aria-label="Permalink to {title}">#</a></h{level}>')
    inner = f'<div class="page-body">\n{body}\n</div>' if body else ""
    return f'<{tag} class="{cls}" id="{section.anchor}">\n{heading}\n{source}\n{inner}\n{children}\n</{tag}>'


def render_part(part: ManualPart, ctx: Context, anchor: str) -> str:
    ctx.part = part
    pages = f"PDF pages {part.first}–{part.last}"
    intro = (f'<p class="mt-source"><a href="{pdf_url(part.doc.filename, part.first)}" target="_blank" '
             f'rel="noopener">{escape(part.doc.filename)}, {pages}</a></p>')
    sections = "\n".join(render_section(section, ctx) for section in part.sections)
    return (f'<section class="doc-manual" id="{anchor}">\n<h2 class="doc-content-heading">'
            f'{escape(part.part.label)}</h2>\n{intro}\n{sections}\n</section>')


START_HERE = (
    ("Not sure where to start", r"^(General Checkout|Checkout Guide|Read This First)"),
    ("Won't power on / battery problems", r"^Power Systems? Checkout"),
    ("Error code on screen", r"^Numeric Error Codes"),
    ("Beeps on startup", r"^Beep Symptoms"),
    ("Forgotten password", r"Password"),
    ("Where things are", r"^Locations"),
    ("Taking it apart", r"^FRU Removals"),
    ("Need a part number", r"^Parts? List"),
)

# reference.js fills the results from the page's own headings; without
# JavaScript the box stays hidden.
FIND = ('<div class="mt-find" data-mt="{mt}" hidden><label for="section-search">Find a section</label>'
        '<div class="mt-find-box"><input id="section-search" type="search" autocomplete="off" spellcheck="false" '
        'placeholder="Part, symptom or error code" role="combobox" aria-autocomplete="list" '
        'aria-expanded="false" aria-controls="section-results">'
        '<ul class="mt-find-results" id="section-results" role="listbox" aria-label="Matching sections" hidden>'
        '</ul></div><p class="sr-only" role="status" aria-live="polite"></p></div>')


def start_here(parts: list[ManualPart], mt: str) -> str:
    if not parts:
        return ""
    sections = list(parts[0].walk())
    items = []
    for label, pattern in START_HERE:
        hit = next((s for s in sections if re.search(pattern, s.title, re.I)), None)
        if hit:
            items.append(f'<li><span class="mt-triage-symptom">{escape(label)}</span>'
                         f'<a href="#{hit.anchor}">{escape(hit.title)}</a></li>')
    routes = '<ul class="mt-triage-list">' + "".join(items) + "</ul>" if items else ""
    return (f'<nav class="mt-triage" id="start-here" aria-label="Where to start">{routes}'
            f'{FIND.format(mt=escape(mt))}</nav>')
