"""Render machine reference pages: Jinja templates under web/templates/parts/.

Figures are written once as SVG files under web/static/images/parts/<pdf>/;
step flowcharts are inlined so their text stays searchable. Cross-references
("“Memory Checkout” on page 26", "Battery Pack (1020)") link to the section on
the page when it is there and to the PDF page otherwise.
"""

from __future__ import annotations

from html import escape
import os
from pathlib import Path
import re
import tempfile

from . import blocks as B
from . import flow
from . import svg
from .manual import ManualPart, Section, norm, slug

ROOT = Path(__file__).resolve().parents[2]
ART_DIR = ROOT / "web" / "static" / "images" / "parts"
ART_URL = "/static/images/parts"
SCALE = 1.5  # CSS pixels per PDF point for drawings

QUOTED = re.compile(
    r"“(?P<title>[^”<]{2,160})”(?P<mid>(?:\s|<[^>]+>)*on(?:\s|<[^>]+>)+page(?:\s|<[^>]+>)+)"
    r"(?P<num>\d{1,3})\b"
)
PAGE_REF = re.compile(r"\b(?P<word>[Pp]age)(?P<sp>\s+)(?P<num>\d{1,3})\b")
REMOVAL_REF = re.compile(r"\((?P<num>[1-9]\d{3})\)")
PART_REF = re.compile(
    r"\b(?P<lead>P/N:?\s+|[Pp]art [Nn]umber\s+)(?P<num>\d{2}[A-Z]\d{4}|\d{7})\b"
)
TAG = re.compile(r"(<[^>]+>)")


def write_text_atomic(path: Path, content: str) -> None:
    """Write UTF-8 text (LF newlines) via a sibling temp file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def pdf_url(filename: str, page: int | None = None) -> str:
    return f"/static/pdf/{filename}" + (f"#page={page}" if page else "")


class Art:
    """SVG drawings written during this run; machines that share a chapter share files."""

    def __init__(self, out_dir: Path | None = None) -> None:
        self.out_dir = out_dir if out_dir is not None else ART_DIR
        self.written: dict[str, tuple[float, float]] = {}

    def figure(self, figure: B.Figure, title: str) -> tuple[str, float, float]:
        region = figure.region
        key = f"{region.page.document.key}/p{region.page.number:03d}-{region.index}.svg"
        if key not in self.written:
            write_text_atomic(
                self.out_dir / key,
                svg.render(region.rect, region.drawings, region.spans, title=title),
            )
            self.written[key] = (region.rect.width + 4, region.rect.height + 4)
        width, height = self.written[key]
        return f"{ART_URL}/{key}", width, height

    def sheet(self, page) -> tuple[str, float, float]:
        """A whole page (a PSREF sheet) as one drawing."""
        key = f"{page.document.key}/p{page.number:03d}.svg"
        if key not in self.written:
            write_text_atomic(
                self.out_dir / key,
                svg.render(
                    page.rect, page.drawings, page.spans + page.footer_spans, pad=0
                ),
            )
            self.written[key] = (page.rect.width, page.rect.height)
        width, height = self.written[key]
        return f"{ART_URL}/{key}", width, height

    def embedded(self, art, title: str) -> tuple[str, float, float]:
        """An embedded graphic extracted from inside a diagnostic flowchart step."""
        key = f"{art.doc_key}/p{art.page_number:03d}-flow{art.index}.svg"
        if key not in self.written:
            write_text_atomic(
                self.out_dir / key,
                svg.render(art.rect, art.drawings, art.spans, title=title),
            )
            self.written[key] = (art.rect.width + 4, art.rect.height + 4)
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
        self.targets: list[tuple[ManualPart, str, str, int, int]] = (
            []
        )  # part, title, anchor, first, last
        for part in parts:
            for section in part.walk():
                section.anchor = self.unique(part.part.prefix + slug(section.title))
                self.targets.append(
                    (
                        part,
                        section.title,
                        section.anchor,
                        section.page,
                        max(section.last_page, section.page),
                    )
                )
                for block in _flatten(section.blocks):
                    title = (
                        _run_in_title(block, part.doc.body_size)
                        if isinstance(block, B.Para)
                        else None
                    )
                    if isinstance(block, B.Heading):
                        title = block.text
                    if title:
                        block.anchor = self.unique(part.part.prefix + slug(title))
                        self.targets.append(
                            (part, title, block.anchor, block.page, block.page)
                        )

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
            hits = [
                t
                for t in same
                if norm(t[1]) == want
                or (
                    len(want) >= 8
                    and (norm(t[1]).startswith(want) or want.startswith(norm(t[1])))
                )
            ]
            if hits:
                hits.sort(
                    key=lambda t: (
                        bool(physical) and not t[3] - 1 <= physical <= t[4] + 1,
                        norm(t[1]) != want,
                    )
                )
                return "#" + hits[0][2]
            if want.startswith("product overview"):
                return "#specifications"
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
                    return (
                        f'{_a(href)}{m["word"]}{m["sp"]}{m["num"]}</a>'
                        if href
                        else m[0]
                    )

                def removal(m: re.Match) -> str:
                    href = self.removal(m["num"])
                    return f'({_a(href)}{m["num"]}</a>)' if href else m[0]

                def part(m: re.Match) -> str:
                    return f'{m["lead"]}{fru_link(m["num"])}'

                out.append(
                    PART_REF.sub(
                        part, REMOVAL_REF.sub(removal, PAGE_REF.sub(page, token))
                    )
                )
        return "".join(out)


def fru_link(number: str) -> str:
    return f'<a class="fru" href="/fru?q={number}" rel="nofollow">{number}</a>'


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
        lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
        if run.bold:
            core = f"<strong>{core}</strong>"
        if run.italic:
            core = f"<em>{core}</em>"
        out.append(lead + core + trail)
    return re.sub(r"\s+", " ", "".join(out)).strip()


# -- blocks ------------------------------------------------------------------
def _merge_tables(blocks: list) -> list:
    """Rejoin a table or parts list that IBM continued on the same or next page."""
    out: list = []
    for block in blocks:
        prev = out[-1] if out else None
        if (
            isinstance(block, B.Table)
            and isinstance(prev, B.Table)
            and block.columns == prev.columns
            and block.page in (prev.page, prev.page + 1)
        ):
            rows = block.rows
            if (
                block.header_rows
                and prev.header_rows
                and _row_text(block.rows[0]) == _row_text(prev.rows[0])
            ):
                rows = rows[1:]
            prev.rows.extend(rows)
            prev.page = block.page  # a third page can continue it again
            continue
        if isinstance(block, B.PartsTable) and isinstance(prev, B.PartsTable):
            prev.rows.extend(block.rows)
            prev.page = block.page
            continue
        out.append(block)
    return out


def _row_text(row: list[B.Cell]) -> str:
    return "|".join(
        B.plain(b.runs) for c in row for b in c.blocks if isinstance(b, B.Para)
    )


def _is_prose(block) -> bool:
    return isinstance(block, (B.Para, B.ListBlock, B.Note, B.Box))


def _is_bridge(block) -> bool:
    """Short caption, note, box or subheading that may sit between a diagram and its table/legend.
    Excludes long explanatory paragraphs and bold run-in topic headings (e.g. 'Device ID:').
    """
    if isinstance(block, B.Para):
        return not block.anchor and len(block.text) <= 160
    return isinstance(block, (B.Note, B.Box, B.Heading))


def _figure_dims(figure: B.Figure) -> tuple[float, float] | None:
    rect = getattr(figure.region, "rect", None)
    if rect is None:
        return None
    return (rect.width + 4) * SCALE, (rect.height + 4) * SCALE


def _is_compact_figure(figure: B.Figure) -> bool:
    """True only for genuine tiny inline icons/symbols (<= 58 px) or unlabelled
    single-line decorative/icon strips, not small technical pinout diagrams."""
    dims = _figure_dims(figure)
    if dims is None:
        return False
    w, h = dims
    if max(w, h) <= 58:
        return True
    spans = getattr(figure.region, "spans", ())
    return h <= 24 and not spans


def _is_medium_figure(figure: B.Figure) -> bool:
    """Small-to-medium technical drawing (connector pinout, AC plug, probe diagram)
    that should scale up comfortably (~18-22 rem) rather than icon-sized or huge."""
    dims = _figure_dims(figure)
    if dims is None or _is_compact_figure(figure):
        return False
    w, h = dims
    return w < 170 and h < 220


def _is_wide_figure(figure: B.Figure) -> bool:
    """Wide horizontal strip (status panel, connector bar) that reads better full-width."""
    dims = _figure_dims(figure)
    if dims is None or _is_compact_figure(figure):
        return False
    w, h = dims
    return w >= 180 and (w / max(h, 1.0)) > 2.2


def _figure_group(figures: list[B.Figure], ctx: Context) -> str:
    rendered = "\n".join(_figure(fig, ctx) for fig in figures)
    if len(figures) > 1 and not all(_is_compact_figure(f) for f in figures):
        return f'<div class="figure-row">\n{rendered}\n</div>'
    return rendered


def _slide_labels(
    figs: list[tuple[str | None, str | None, B.Figure]], fallback_base: str = ""
) -> list[str]:
    """Derive distinct, concise view tab labels for 1+ captioned figures."""
    if len(figs) <= 1:
        return [figs[0][0] or ""] if figs else []
    base = ""
    if not figs[0][0] and figs[1][0]:
        m = re.match(r"^(.*?)\s*\(continued\)\s*$", figs[1][0], re.I)
        if m and m.group(1).strip():
            base = m.group(1).strip()
    if not base:
        base = fallback_base
    raw_labels = []
    for idx, (caption, _, _) in enumerate(figs, 1):
        if caption:
            raw_labels.append(caption)
        elif idx == 1 and base:
            raw_labels.append(base)
        else:
            raw_labels.append(f"View {idx}")
    # If IBM repeated the identical caption across multiple diagrams (e.g. 701C's three
    # "ThinkPad 701C/701CS Exploded View" pages), number them cleanly.
    if len(set(raw_labels)) < len(raw_labels):
        seen_counts: dict[str, int] = {}
        totals: dict[str, int] = {}
        for lbl in raw_labels:
            totals[lbl] = totals.get(lbl, 0) + 1
        out = []
        for lbl in raw_labels:
            if totals[lbl] > 1:
                seen_counts[lbl] = seen_counts.get(lbl, 0) + 1
                short = re.sub(r"^.*?(Exploded View)\b", r"\1", lbl, flags=re.I)
                out.append(f"{short} {seen_counts[lbl]}")
            else:
                out.append(lbl)
        return out
    return raw_labels


def _render_explorer_art(
    figs: list[tuple[str | None, str | None, B.Figure]], ctx: Context, extra_cls: str
) -> str:
    """Render the left diagram pane of the unified Callout Explorer control."""
    labels = _slide_labels(figs)
    slides = []
    for (caption, anchor, fig), label in zip(figs, labels):
        id_attr = f' id="{anchor}"' if anchor else ""
        cap_html = (
            f'<p class="figure-slide-caption">{escape(caption)}</p>\n'
            if caption
            else ""
        )
        slides.append(
            f'<div class="explorer-slide"{id_attr} data-slide-label="{escape(label)}">\n'
            f"{cap_html}{_figure(fig, ctx)}\n</div>"
        )
    return f'<div class="explorer-art {extra_cls}">\n' + "\n".join(slides) + "\n</div>"


def _figure_with_table(
    figs: list[tuple[str | None, str | None, B.Figure]],
    table_html: str,
    ctx: Context,
    lead_html: str = "",
    short: bool = False,
) -> str:
    art = _render_explorer_art(figs, ctx, "figure-parts-art")
    inner_table = f"{lead_html}\n{table_html}" if lead_html else table_html
    classes = ["figure-parts", "callout-explorer"]
    if short:
        classes.append("figure-parts-short")
    if len(figs) > 1:
        classes.append("callout-explorer-multi")
    return (
        f'<div class="{" ".join(classes)}" data-callout-explorer>\n{art}\n'
        f'<div class="explorer-key figure-parts-table">\n{inner_table}\n</div>\n</div>'
    )


def _figure_with_prose(
    prose_blocks: list, figures: list[B.Figure], ctx: Context, level: int
) -> str:
    text = "\n".join(
        x for x in (render_block(b, ctx, level) for b in prose_blocks) if x
    )
    art = _figure_group(figures, ctx)
    return (
        f'<div class="figure-split">\n<div class="figure-split-text">\n{text}\n</div>\n'
        f'<div class="figure-split-art">\n{art}\n</div>\n</div>'
    )


def _find_table_or_legend_after(blocks: list, start: int) -> tuple[int, list] | None:
    """Look past up to 3 short bridging blocks (caption/note/box) for a PartsTable, compact Table or Legend."""
    n = len(blocks)
    for skip in range(0, 4):
        idx = start + skip
        if idx >= n:
            break
        blk = blocks[idx]
        if isinstance(blk, B.PartsTable):
            return idx, blocks[start:idx]
        if skip <= 2 and (
            isinstance(blk, B.Legend) or (isinstance(blk, B.Table) and blk.columns <= 4)
        ):
            return idx, blocks[start:idx]
        if not _is_bridge(blk):
            break
    return None


CAPTION_HEADING = re.compile(
    r"\b(exploded\s+view|front\s+view|rear\s+view|top\s+view|bottom\s+view|inside\s+view|parts\s+list|models?\s+\d)\b",
    re.I,
)


def _is_figure_caption(block) -> bool:
    """Short title-like line naming a following diagram (e.g. 'Model CL57 Exploded View').
    Major procedure headings like 'Disassembling the LCD Assembly' are never captions.
    """
    if isinstance(block, B.Heading):
        return len(block.text) <= 80 and bool(CAPTION_HEADING.search(block.text))
    if isinstance(block, B.Para):
        txt = block.text.strip()
        return (
            0 < len(txt) <= 75
            and not block.anchor
            and not txt.endswith((".", "?", "!", ":"))
        )
    return False


def _is_small_example_icon(figure: B.Figure) -> bool:
    """Small unlabelled example icon (e.g. Diagnostic Error Codes 'X [chip] DEV 001' at 69x65 px)
    that illustrates surrounding text rather than pairing with a later table."""
    dims = _figure_dims(figure)
    if dims is None:
        return False
    w, h = dims
    spans = getattr(figure.region, "spans", ())
    return max(w, h) <= 95 and not spans


def _collect_captioned_figures(
    blocks: list, start: int
) -> tuple[list[tuple[str | None, str | None, B.Figure]], int]:
    """Collect 1+ non-compact Figures starting at a Figure or a figure caption + Figure,
    continuing across consecutive Figures separated by short captions such as
    'Parts Listing (continued)' or repeated 'Exploded View' headings."""
    n = len(blocks)
    figs: list[tuple[str | None, str | None, B.Figure]] = []
    cur = start
    cap: str | None = None
    cap_anchor: str | None = None
    if (
        cur < n
        and _is_figure_caption(blocks[cur])
        and cur + 1 < n
        and isinstance(blocks[cur + 1], B.Figure)
    ):
        if not _is_compact_figure(blocks[cur + 1]):
            cap = blocks[cur].text.strip()
            cap_anchor = getattr(blocks[cur], "anchor", "") or None
            cur += 1
    while cur < n:
        if isinstance(blocks[cur], B.Figure):
            if _is_compact_figure(blocks[cur]):
                if figs:
                    break
                return [], start
            figs.append((cap, cap_anchor, blocks[cur]))
            cap = None
            cap_anchor = None
            cur += 1
            continue
        if (
            figs
            and _is_figure_caption(blocks[cur])
            and cur + 1 < n
            and isinstance(blocks[cur + 1], B.Figure)
            and not _is_compact_figure(blocks[cur + 1])
        ):
            cap = blocks[cur].text.strip()
            cap_anchor = getattr(blocks[cur], "anchor", "") or None
            cur += 1
            continue
        break
    return figs, cur


def _collect_following_legend_procedure(
    blocks: list, start: int
) -> tuple[list, int] | None:
    """After 1+ exploded/view figures, check if a multi-block numbered callout procedure
    follows (e.g. ThinkPad 701C's 3 Exploded Views -> intro + 34 numbered steps, or
    Disassembling the LCD Assembly's Exploded View -> Safety Notice + 12 numbered steps).
    """
    n = len(blocks)
    first_leg = None
    for skip in range(0, 6):
        idx = start + skip
        if idx >= n:
            break
        blk = blocks[idx]
        if isinstance(blk, B.Legend):
            first_leg = idx
            break
        if not isinstance(blk, (B.Para, B.ListBlock, B.Note, B.Box)):
            break
    if first_leg is None:
        return None
    # Collect from `start` across all Legend segments and intervening prose/notes/lists/boxes
    # until a section boundary (Heading, Figure, Table, PartsTable, Flow).
    end = first_leg + 1
    last_leg = first_leg
    while end < n:
        blk = blocks[end]
        if isinstance(blk, B.Legend):
            last_leg = end
            end += 1
            continue
        if isinstance(blk, (B.Para, B.ListBlock, B.Note, B.Box)):
            end += 1
            continue
        break
    # Include trailing notes/boxes/short paragraphs right after the last legend item (up to 4)
    # when stopping at a Heading/end-of-section, otherwise stop at the last Legend.
    if end - (last_leg + 1) > 4:
        end = last_leg + 1
    return blocks[start:end], end


def _collect_legend_group(
    blocks: list, start: int
) -> tuple[list, list[tuple[str | None, str | None, B.Figure]], int] | None:
    """Starting at a Legend, collect any continued Legend segments (and inline notes)
    plus the 1+ Figures (with optional captions) that belong beside it."""
    n = len(blocks)
    key_blocks: list = [blocks[start]]
    j = start + 1

    # Absorb any additional Legend segments separated by up to 3 prose/note/list blocks.
    while j < n:
        if isinstance(blocks[j], B.Legend):
            key_blocks.append(blocks[j])
            j += 1
            continue
        found_more_legend = False
        for skip in range(1, 4):
            if j + skip >= n:
                break
            if not _is_prose(blocks[j + skip - 1]):
                break
            if isinstance(blocks[j + skip], B.Legend):
                key_blocks.extend(blocks[j : j + skip + 1])
                j += skip + 1
                found_more_legend = True
                break
        if not found_more_legend:
            break

    # Look past up to 3 trailing explanatory blocks (notes/para/list) or a caption for the first Figure.
    fig_start = None
    first_caption: str | None = None
    first_anchor: str | None = None
    for skip in range(0, 4):
        idx = j + skip
        if idx >= n:
            break
        if isinstance(blocks[idx], B.Figure):
            bridge = blocks[j:idx]
            if bridge and _is_figure_caption(bridge[-1]):
                first_caption = bridge[-1].text.strip()
                first_anchor = getattr(bridge[-1], "anchor", "") or None
                key_blocks.extend(bridge[:-1])
            else:
                key_blocks.extend(bridge)
            fig_start = idx
            break
        if not (_is_prose(blocks[idx]) or isinstance(blocks[idx], B.Heading)):
            break

    if fig_start is None:
        return None

    # Collect one or more (optional caption, anchor, Figure) items, stopping before a Figure
    # that clearly belongs to a following PartsTable or Table.
    figs: list[tuple[str | None, str | None, B.Figure]] = []
    cur = fig_start
    cap = first_caption
    cap_anchor = first_anchor
    while cur < n:
        if isinstance(blocks[cur], B.Figure):
            fig = blocks[cur]
            if _is_compact_figure(fig):
                break
            if figs and _find_table_or_legend_after(blocks, cur + 1) is not None:
                break
            figs.append((cap, cap_anchor, fig))
            cap = None
            cap_anchor = None
            cur += 1
            continue
        if (
            _is_figure_caption(blocks[cur])
            and cur + 1 < n
            and isinstance(blocks[cur + 1], B.Figure)
        ):
            nxt_fig = blocks[cur + 1]
            if _is_compact_figure(nxt_fig):
                break
            if figs and _find_table_or_legend_after(blocks, cur + 2) is not None:
                break
            cap = blocks[cur].text.strip()
            cap_anchor = getattr(blocks[cur], "anchor", "") or None
            cur += 1
            continue
        break

    if not figs:
        return None
    return key_blocks, figs, cur


def _figure_legend_group(
    figs: list[tuple[str | None, str | None, B.Figure]],
    key_blocks: list,
    ctx: Context,
    level: int,
) -> str:
    """Side-by-side Callout Explorer pairing 1+ captioned diagrams with a callout key."""
    art = _render_explorer_art(figs, ctx, "figure-legend-art")
    key_html = "\n".join(
        x for x in (render_block(b, ctx, level) for b in key_blocks) if x
    )
    multi = " callout-explorer-multi figure-legend-multi" if len(figs) > 1 else ""
    return (
        f'<div class="figure-legend-group callout-explorer{multi}" data-callout-explorer>\n{art}\n'
        f'<div class="explorer-key figure-legend-key">\n{key_html}\n</div>\n</div>'
    )


def render_blocks(blocks: list, ctx: Context, level: int) -> str:
    blocks = _merge_tables(blocks)
    out: list[str] = []
    i = 0
    n = len(blocks)
    while i < n:
        block = blocks[i]
        nxt = blocks[i + 1] if i + 1 < n else None

        # Coalesce consecutive Flow pages into one interactive diagnostic guide.
        if isinstance(block, B.Flow):
            j = i
            while j < n and isinstance(blocks[j], B.Flow):
                j += 1
            title = ctx.titles[-1] if ctx.titles else "Diagnostic flowchart"
            out.append(flow.render_flow(blocks[i:j], ctx, title))
            i = j
            continue

        # Legend (or multi-segment Legend with inline notes) + 1 or more captioned Figures:
        # keep every numbered removal/location item side by side with its diagram(s).
        if isinstance(block, B.Legend):
            grouped = _collect_legend_group(blocks, i)
            if grouped is not None:
                key_blocks, figs, end_idx = grouped
                if (
                    len(key_blocks) == 1
                    and len(figs) == 1
                    and not figs[0][0]
                    and not figs[0][1]
                ):
                    out.append(_figure_with_legend(figs[0][2], key_blocks[0], ctx))
                else:
                    out.append(_figure_legend_group(figs, key_blocks, ctx, level))
                i = end_idx
                continue

        # Caption + Figure(s) followed by a multi-block numbered procedure or table
        # (e.g. ThinkPad 701C's 3 Exploded Views before its 34 disassembly steps).
        if (
            _is_figure_caption(block)
            and isinstance(nxt, B.Figure)
            and not _is_compact_figure(nxt)
        ):
            cap_figs, cap_end = _collect_captioned_figures(blocks, i)
            if cap_figs:
                proc = _collect_following_legend_procedure(blocks, cap_end)
                if proc is not None:
                    key_blocks, end_idx = proc
                    out.append(_figure_legend_group(cap_figs, key_blocks, ctx, level))
                    i = end_idx
                    continue
                match = _find_table_or_legend_after(blocks, cap_end)
                if match is not None:
                    target_idx, bridge = match
                    target = blocks[target_idx]
                    lead = "\n".join(
                        x for x in (render_block(b, ctx, level) for b in bridge) if x
                    )
                    if isinstance(target, B.PartsTable):
                        out.append(
                            _figure_with_table(cap_figs, _parts(target, ctx), ctx, lead)
                        )
                        i = target_idx + 1
                        continue
                    if isinstance(target, B.Table) and target.columns <= 4:
                        body_rows = max(0, len(target.rows) - target.header_rows)
                        out.append(
                            _figure_with_table(
                                cap_figs,
                                _table(target, ctx, level),
                                ctx,
                                lead,
                                short=body_rows <= 6,
                            )
                        )
                        i = target_idx + 1
                        continue

        # One or more figures (including captioned continuation figures such as
        # "Parts Listing (continued)"): pair with a following multi-block Legend
        # procedure, Legend, PartsTable, compact Table, or short explanatory prose.
        if isinstance(block, B.Figure):
            if _is_compact_figure(block):
                out.append(_figure(block, ctx))
                i += 1
                continue
            captioned_figs, cap_end = _collect_captioned_figures(blocks, i)
            plain_end = i
            while (
                plain_end < n
                and isinstance(blocks[plain_end], B.Figure)
                and not _is_compact_figure(blocks[plain_end])
            ):
                plain_end += 1
            plain_figs = [(None, None, f) for f in blocks[i:plain_end]]

            # Check for a multi-block numbered procedure after the figure(s) (e.g. LCD disassembly).
            proc_cap = (
                _collect_following_legend_procedure(blocks, cap_end)
                if len(captioned_figs) > len(plain_figs)
                else None
            )
            proc_plain = _collect_following_legend_procedure(blocks, plain_end)
            if proc_cap is not None:
                key_blocks, end_idx = proc_cap
                out.append(_figure_legend_group(captioned_figs, key_blocks, ctx, level))
                i = end_idx
                continue
            if proc_plain is not None:
                key_blocks, end_idx = proc_plain
                if (
                    len(plain_figs) == 1
                    and len(key_blocks) == 1
                    and isinstance(key_blocks[0], B.Legend)
                ):
                    out.append(
                        _figure_with_legend(plain_figs[0][2], key_blocks[0], ctx)
                    )
                else:
                    out.append(_figure_legend_group(plain_figs, key_blocks, ctx, level))
                i = end_idx
                continue

            # Prefer the full multi-figure captioned sequence when it leads into a table/legend.
            match_cap = (
                _find_table_or_legend_after(blocks, cap_end)
                if len(captioned_figs) > len(plain_figs)
                else None
            )
            match_plain = _find_table_or_legend_after(blocks, plain_end)
            if match_cap is not None:
                use_figs, match = captioned_figs, match_cap
            else:
                use_figs, match = plain_figs, match_plain

            raw_figs = [item[2] for item in use_figs]
            if match is not None and raw_figs:
                target_idx, bridge = match
                target = blocks[target_idx]
                # Never stretch a small unlabelled example icon (e.g. Diagnostic Error Codes)
                # beside a table on a later page.
                skip_small_table = (
                    isinstance(target, B.Table)
                    and len(raw_figs) == 1
                    and _is_small_example_icon(raw_figs[0])
                    and target.page != raw_figs[0].page
                )
                if not skip_small_table:
                    lead = "\n".join(
                        x for x in (render_block(b, ctx, level) for b in bridge) if x
                    )
                    if isinstance(target, B.Legend):
                        if len(use_figs) == 1 and not use_figs[0][0] and not lead:
                            out.append(_figure_with_legend(raw_figs[0], target, ctx))
                        else:
                            out.append(
                                _figure_legend_group(
                                    use_figs, bridge + [target], ctx, level
                                )
                            )
                        i = target_idx + 1
                        continue
                    if isinstance(target, B.PartsTable):
                        out.append(
                            _figure_with_table(use_figs, _parts(target, ctx), ctx, lead)
                        )
                        i = target_idx + 1
                        continue
                    if isinstance(target, B.Table) and target.columns <= 4:
                        body_rows = max(0, len(target.rows) - target.header_rows)
                        out.append(
                            _figure_with_table(
                                use_figs,
                                _table(target, ctx, level),
                                ctx,
                                lead,
                                short=body_rows <= 6,
                            )
                        )
                        i = target_idx + 1
                        continue
            # Figure(s) followed by short explanatory prose (only for real non-wide diagrams).
            j = plain_end
            figs = blocks[i:j]
            k = j
            while k < n and _is_prose(blocks[k]):
                k += 1
            if (
                k > j
                and (k - j) <= 6
                and not all(_is_compact_figure(f) for f in figs)
                and not all(_is_small_example_icon(f) for f in figs)
                and not any(_is_wide_figure(f) for f in figs)
                and (k == n or not isinstance(blocks[k], B.Figure))
            ):
                out.append(_figure_with_prose(blocks[j:k], figs, ctx, level))
                i = k
                continue
            out.append(_figure_group(figs, ctx))
            i = j
            continue

        # Parts table followed directly by its figure (occasional manual ordering).
        if isinstance(block, B.PartsTable) and isinstance(nxt, B.Figure):
            cap_figs, end_idx = _collect_captioned_figures(blocks, i + 1)
            out.append(_figure_with_table(cap_figs, _parts(block, ctx), ctx))
            i = end_idx
            continue

        # Short prose/notes/steps followed directly by figure(s) (common in FRU removals):
        # place the instructions beside the drawing unless the figure belongs to a following
        # legend or parts/reference table.
        if _is_prose(block):
            j = i
            while j < n and _is_prose(blocks[j]):
                # Stop before a short caption that introduces a captioned figure group.
                if (
                    j > i
                    and _is_figure_caption(blocks[j])
                    and j + 1 < n
                    and isinstance(blocks[j + 1], B.Figure)
                ):
                    break
                j += 1
            if j < n and isinstance(blocks[j], B.Figure) and (j - i) <= 6:
                k = j
                while k < n and isinstance(blocks[k], B.Figure):
                    k += 1
                figs = list(blocks[j:k])
                if (
                    not all(_is_compact_figure(f) for f in figs)
                    and not all(_is_small_example_icon(f) for f in figs)
                    and not any(_is_wide_figure(f) for f in figs)
                    and _find_table_or_legend_after(blocks, k) is None
                    and _collect_following_legend_procedure(blocks, k) is None
                ):
                    prose = list(blocks[i:j])
                    # Include a short trailing note (e.g. "After replacing...") beside the drawing too.
                    if k < n and isinstance(blocks[k], B.Note) and len(prose) < 6:
                        prose.append(blocks[k])
                        k += 1
                    out.append(_figure_with_prose(prose, figs, ctx, level))
                    i = k
                    continue
            for b in blocks[i:j]:
                out.append(render_block(b, ctx, level))
            i = j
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
        items = "\n".join(
            f"<li>{_inline_or_blocks(item.blocks, ctx, level)}</li>"
            for item in block.items
        )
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
        title_plain = B.plain(block.title).lower() if block.title else ""
        mod = ""
        if title_plain.startswith(("danger", "safety notice")):
            mod = " hmm-box-danger"
        elif title_plain.startswith(("attention", "caution", "warning", "important")):
            mod = " hmm-box-caution"
        title = (
            f'<p class="hmm-box-title">{ctx.link(runs_html(block.title))}</p>\n'
            if block.title
            else ""
        )
        return f'<div class="hmm-box{mod}">\n{title}{render_blocks(block.blocks, ctx, level)}\n</div>'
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
        return (
            '<div class="hmm-flow">'
            f"{svg.render(region.rect, region.drawings, region.spans, title=title)}</div>"
        )
    return ""


def _inline_or_blocks(blocks: list, ctx: Context, level: int) -> str:
    if len(blocks) == 1 and isinstance(blocks[0], B.Para) and not blocks[0].anchor:
        return ctx.link(runs_html(blocks[0].runs))
    return render_blocks(blocks, ctx, level)


def _legend(legend: B.Legend, ctx: Context) -> str:
    items = "\n".join(
        f'<li data-callout="{escape(e.callout)}"><span class="callout-num">{escape(e.callout)}</span> '
        f"{ctx.link(runs_html(e.runs))}</li>"
        for e in legend.entries
    )
    return f'<ol class="callout-legend">\n{items}\n</ol>'


_CALLOUT = r"(?:\d{1,3}[A-Za-z]?|[A-Za-z]\d{0,2})"
_CALLOUT_LABELS = re.compile(rf"{_CALLOUT}(?:\s+{_CALLOUT})*")


def _drawn_callouts(figure: B.Figure) -> list[str]:
    """Callout labels present as text in the drawing; many drawings outline theirs instead.

    Neighbouring labels can share one span ("2 3"). reference.js reads labels the same way.
    """
    labels: dict[str, None] = {}
    for span in getattr(figure.region, "spans", None) or ():
        text = (span.callout or span.text).strip()
        if span.horizontal and _CALLOUT_LABELS.fullmatch(text):
            labels.update(dict.fromkeys(text.split()))
    return list(labels)


def _figure(figure: B.Figure, ctx: Context, legend: B.Legend | None = None) -> str:
    title = ctx.titles[-1] if ctx.titles else "Service drawing"
    alt = f"Drawing: {title}"
    if legend and legend.entries:
        alt += f", callouts {legend.entries[0].callout} to {legend.entries[-1].callout}"
    src, width, height = ctx.art.figure(figure, alt)
    px_w, px_h = round(width * SCALE), round(height * SCALE)
    compact = _is_compact_figure(figure)
    classes = ["hmm-figure"]
    extra = ""
    if compact:
        classes.append("hmm-figure-compact")
    else:
        if _is_medium_figure(figure):
            classes.append("figure-medium")
        elif px_h / max(px_w, 1) >= 1.55:
            classes.append("figure-tall")
        elif px_w / max(px_h, 1) > 2.2:
            classes.append("figure-wide")
        extra = f' data-diagram-title="{escape(title)}" data-diagram-w="{width:.2f}" data-diagram-h="{height:.2f}"'
        callouts = _drawn_callouts(figure)
        if callouts:
            extra += f' data-callouts="{escape(" ".join(callouts))}"'
    return (
        f'<figure class="{" ".join(classes)}"{extra}><a class="img-full" href="{src}" target="_blank" rel="noopener">'
        f'<img src="{src}" width="{px_w}" height="{px_h}" '
        f'alt="{escape(alt)}" loading="lazy" decoding="async"></a></figure>'
    )


def _figure_with_legend(figure: B.Figure, legend: B.Legend, ctx: Context) -> str:
    return (
        f'<div class="figure-legend callout-explorer" data-callout-explorer>\n'
        f"{_figure(figure, ctx, legend)}\n{_legend(legend, ctx)}\n</div>"
    )


def _table(table: B.Table, ctx: Context, level: int) -> str:
    rows = []
    for row in table.rows:
        cells = []
        for cell in row:
            tag = "th" if cell.header else "td"
            attrs = ""
            if cell.colspan > 1:
                attrs += f' colspan="{cell.colspan}"'
            if cell.rowspan > 1:
                attrs += f' rowspan="{cell.rowspan}"'
            if cell.header:
                attrs += ' scope="col"'
            text = (
                cell.blocks[0].text
                if len(cell.blocks) == 1 and isinstance(cell.blocks[0], B.Para)
                else ""
            )
            content = (
                fru_link(text)
                if B.FRU.match(text)
                else _inline_or_blocks(cell.blocks, ctx, level)
            )
            cells.append(f"<{tag}{attrs}>{content}</{tag}>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = "".join(rows[: table.header_rows])
    body = "\n".join(rows[table.header_rows :])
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
            rows.append(
                f'<tr class="group-row"><th colspan="{span}" scope="colgroup">{text}</th></tr>'
            )
        elif row.kind == "note":
            rows.append(f'<tr class="note-row"><td colspan="{span}">{text}</td></tr>')
        else:
            frus = "".join(f"<td>{fru_link(n)}</td>" for n in row.frus)
            frus += "<td></td>" * (columns - len(row.frus))
            cls = ' class="sub-item"' if row.level else ""
            idx_clean = row.index.strip()
            callout = f' data-callout="{escape(idx_clean)}"' if idx_clean else ""
            rows.append(
                f"<tr{cls}{callout}><td>{escape(row.index)}</td><td>{text}</td>{frus}</tr>"
            )
    body = "\n".join(rows)
    return (
        '<div class="table-scroll"><table class="data-table parts-table"><thead><tr>'
        f'<th scope="col">Index</th><th scope="col">Description</th>{fru_head}</tr></thead>'
        f"<tbody>\n{body}\n</tbody></table></div>"
    )


# -- sections ----------------------------------------------------------------
def render_section(section: Section, ctx: Context) -> str:
    level = min(6, section.depth + 2)
    title = escape(section.title)
    ctx.titles.append(section.title)
    doc = ctx.part.doc
    page = doc.page(section.page)
    printed = page.printed_number
    where = f"page {printed}" if printed else f"PDF page {section.page}"
    source = (
        f'<p class="mt-source"><a href="{pdf_url(doc.filename, section.page)}" target="_blank" '
        f'rel="noopener">Source: {escape(ctx.part.part.label)}, {where}</a></p>'
    )
    body = render_blocks(section.blocks, ctx, level + 1)
    children = "\n".join(render_section(child, ctx) for child in section.children)
    ctx.titles.pop()
    tag, cls = (
        ("section", "doc-group") if section.depth == 1 else ("article", "doc-section")
    )
    heading = (
        f'<h{level} class="doc-section-title">{title} <a class="anchor-link" href="#{section.anchor}" '
        f'aria-label="Permalink to {title}">#</a></h{level}>'
    )
    inner = f'<div class="page-body">\n{body}\n</div>' if body else ""
    return f'<{tag} class="{cls}" id="{section.anchor}">\n{heading}\n{source}\n{inner}\n{children}\n</{tag}>'


def render_part(part: ManualPart, ctx: Context, anchor: str) -> str:
    ctx.part = part
    pages = f"PDF pages {part.first}–{part.last}"
    intro = (
        f'<p class="mt-source"><a href="{pdf_url(part.doc.filename, part.first)}" target="_blank" '
        f'rel="noopener">{escape(part.doc.filename)}, {pages}</a></p>'
    )
    sections = "\n".join(render_section(section, ctx) for section in part.sections)
    return (
        f'<section class="doc-manual" id="{anchor}">\n<h2 class="doc-content-heading">'
        f"{escape(part.part.label)}</h2>\n{intro}\n{sections}\n</section>"
    )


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
FIND = (
    '<div class="mt-find" data-mt="{mt}" hidden><label for="section-search">Find a section</label>'
    '<div class="mt-find-box"><input id="section-search" type="search" autocomplete="off" spellcheck="false" '
    'placeholder="Part, symptom or error code" role="combobox" aria-autocomplete="list" '
    'aria-expanded="false" aria-controls="section-results">'
    '<ul class="mt-find-results" id="section-results" role="listbox" aria-label="Matching sections" hidden>'
    '</ul></div><p class="sr-only" role="status" aria-live="polite"></p></div>'
)


def start_here(parts: list[ManualPart], mt: str) -> str:
    if not parts:
        return ""
    sections = list(parts[0].walk())
    items = []
    for label, pattern in START_HERE:
        hit = next((s for s in sections if re.search(pattern, s.title, re.I)), None)
        if hit:
            items.append(
                f'<li><span class="mt-triage-symptom">{escape(label)}</span>'
                f'<a href="#{hit.anchor}">{escape(hit.title)}</a></li>'
            )
    routes = '<ul class="mt-triage-list">' + "".join(items) + "</ul>" if items else ""
    return (
        f'<nav class="mt-triage" id="start-here" aria-label="Where to start">{routes}'
        f"{FIND.format(mt=escape(mt))}</nav>"
    )
