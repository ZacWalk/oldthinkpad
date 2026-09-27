"""Parse IBM Maintenance Analysis Procedure (MAP) step flowcharts into
structured interactive decision trees.

Every IBM HMM flowchart uses boxed three-digit step numbers (001, 002, ...)
laid out in a depth-first tree: each `Yes / No` question branches right
(+22.3 pt indent) on `No` and continues straight down the same column on `Yes`.
Multi-page continuations (`(Step 007 continues)` / `007 (continued)`) are
merged back into single steps, and embedded screen/connector graphics inside a
step are extracted as crisp vector SVGs.

The HTML output works without JavaScript as a clean, searchable step list with
working `#anchor` jumps and a collapsible original-diagram view; `reference.js`
progressively enhances it into a step-by-step guided troubleshooter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
import re

import fitz

from . import blocks as B
from . import svg
from .layout import Region, centre_in, cluster, contains, segments, step_boxes, union
from .pdf import Row, Span, group_rows

INDENT_STEP = 22.3  # horizontal offset between nested No-branch columns (PDF pt)
STEP_NUM = re.compile(r"^\d{3}$")
SCAFFOLDING = re.compile(
    r"^\(CONTINUED\)$|^\(Step\s+\d{3}\s+continues\)$|^\d{3}\s*\(continued\)$", re.I
)
YES_NO = re.compile(r"^Yes\s+No$|^Yes$|^No$")
GOTO_STEP = re.compile(
    r"\b(?:(?:Go|return|proceed)\s+to|continue\s+(?:with|to))\s+Step\s+(\d{3})(?:\s+on\s+page\s+\d{1,3})?\b",
    re.I,
)
PURE_GOTO = re.compile(
    r"^(?:(?:Go|return)\s+to|continue\s+(?:with|to))\s+Step\s+(\d{3})"
    r"(?:\s+on\s+page\s+\d{1,3})?\.?$",
    re.I,
)
STEP_REF = re.compile(r"\b(Step\s+)(\d{3})(?:\s+on\s+page\s+\d{1,3})?\b")
BULLET = re.compile(r"^[•–−-]\s+")
ORDERED = re.compile(r"^(\d{1,2})\.\s+")
NOTE_LEAD = re.compile(r"^(Note|Attention|Caution|Important|Warning):\s*(.*)$", re.I)


@dataclass
class EmbeddedArt:
    rect: fitz.Rect
    drawings: list[dict]
    spans: list[Span]
    page_number: int
    doc_key: str
    index: int


@dataclass
class FlowStep:
    num: str
    depth: int
    page: int
    rows: list[Row] = field(default_factory=list)
    art: list[EmbeddedArt] = field(default_factory=list)
    question: str = ""
    has_yn: bool = False
    yes_step: str | None = None
    no_step: str | None = None
    goto_step: str | None = None
    pure_redirect: bool = False


def _is_connector_drawing(drawing: dict, step_rects: list[fitz.Rect]) -> bool:
    """True for flowchart spine lines, branch elbows, and step-number boxes."""
    r = drawing["rect"]
    for sr in step_rects:
        if contains(sr, r, 4.0):
            return True
    items = drawing["items"]
    has_curve = any(item[0] in ("c", "qu") for item in items)
    has_diag = any(
        item[0] == "l"
        and abs(item[1].x - item[2].x) > 1.0
        and abs(item[1].y - item[2].y) > 1.0
        for item in items
    )
    if has_curve or has_diag:
        return False
    # Thin axis-aligned lines are flowchart spines/connectors unless enclosed in larger art.
    if r.width <= 3.0 or r.height <= 3.0:
        return True
    # Pure straight-line elbows with <= 3 segments (branch arrows/spines across depths).
    if all(item[0] == "l" for item in items) and len(items) <= 3:
        return True
    # Small L-shaped or U-shaped Yes/No branch elbows (< 35pt wide).
    if r.width < 35.0 and r.height < 40.0:
        return True
    return False


def _extract_step_art(
    region: Region,
    y0: float,
    y1: float,
    step_rects: list[fitz.Rect],
    page_rows: list[Row],
    art_counter: list[int],
) -> tuple[list[EmbeddedArt], set[int]]:
    """Find embedded screen/connector graphics inside a step's vertical slice."""
    band = fitz.Rect(region.rect.x0 - 2, y0 - 2, region.rect.x1 + 2, y1 + 2)
    # Candidate drawings inside this step that are NOT spine lines or step boxes.
    candidates = [
        d
        for d in region.drawings
        if contains(band, d["rect"], 2.0) and not _is_connector_drawing(d, step_rects)
    ]
    if not candidates:
        return [], set()

    arts: list[EmbeddedArt] = []
    claimed_rows: set[int] = set()
    for members in cluster(candidates, tol=16.0):
        rect = members[0]["rect"]
        for d in members[1:]:
            rect = union(rect, d["rect"])
        if rect.width < 90.0 or rect.height < 35.0:
            continue
        # Pull in straight lines/rules that live inside this embedded graphic's frame.
        inner_drawings = [
            d
            for d in region.drawings
            if contains(rect, d["rect"], 2.0)
            and not any(contains(sr, d["rect"], 4.0) for sr in step_rects)
        ]
        # Claim text rows inside the graphic (except Yes/No labels or bold questions).
        art_spans: list[Span] = []
        for row in page_rows:
            if row.y0 < y0 - 2 or row.y1 > y1 + 2:
                continue
            txt = row.text.strip()
            if YES_NO.fullmatch(txt) or (row.bold and txt.endswith("?")):
                continue
            if all(centre_in(s, rect, 3.0) for s in row.spans):
                claimed_rows.add(id(row))
                art_spans.extend(row.spans)
        art_counter[0] += 1
        arts.append(
            EmbeddedArt(
                rect=fitz.Rect(rect),
                drawings=inner_drawings,
                spans=art_spans,
                page_number=region.page.number,
                doc_key=region.page.document.key,
                index=art_counter[0],
            )
        )
    return arts, claimed_rows


def parse_flow(flows: list[B.Flow]) -> list[FlowStep] | None:
    """Parse consecutive Flow blocks into a validated list of FlowStep nodes.

    Returns None if the sequence does not have a recognizable step structure so
    the caller can fall back to the raw SVG flowchart.
    """
    if not flows:
        return None

    steps: list[FlowStep] = []
    current: FlowStep | None = None
    art_counter = [0]

    for fl in flows:
        region = fl.region
        doc = region.page.document
        margin = doc.margins.get(region.page.number % 2, 0.0)
        base_x = margin + 4.4
        segs = [s for d in region.drawings for s in segments(d)]
        sboxes = step_boxes(region.spans, segs)
        sbox_ids = {id(b) for b in sboxes}
        rows = group_rows(region.spans)

        # Locate every step header row on this page (including top-edge clipped boxes).
        step_row_indices: list[tuple[int, str, int, fitz.Rect]] = []
        for idx, row in enumerate(rows):
            txt = row.text.strip()
            is_boxed = any(id(s) in sbox_ids for s in row.spans)
            if not is_boxed and row.bold and STEP_NUM.fullmatch(txt):
                rel = row.x0 - base_x
                if rel >= -4.0 and abs((rel % INDENT_STEP) if rel >= 0 else rel) <= 3.5:
                    is_boxed = True
                elif rel >= -4.0 and abs(INDENT_STEP - (rel % INDENT_STEP)) <= 3.5:
                    is_boxed = True
            if is_boxed and STEP_NUM.fullmatch(txt):
                depth = max(0, round((row.x0 - base_x) / INDENT_STEP))
                box_rect = fitz.Rect(row.x0 - 6, row.y0 - 6, row.x1 + 6, row.y1 + 6)
                step_row_indices.append((idx, txt, depth, box_rect))

        step_rects = [item[3] for item in step_row_indices]

        # Build vertical slices on this page: optional continuation slice before first step box,
        # then one slice per step box.
        slices: list[tuple[FlowStep | None, int, int, float, float]] = []
        if step_row_indices:
            first_idx = step_row_indices[0][0]
            if first_idx > 0 and current is not None:
                y0 = rows[0].y0
                y1 = rows[first_idx].y0 - 4.0
                slices.append((current, 0, first_idx, y0, y1))
            for pos, (r_idx, num, depth, _) in enumerate(step_row_indices):
                st = FlowStep(num=num, depth=depth, page=region.page.number)
                steps.append(st)
                current = st
                end_idx = (
                    step_row_indices[pos + 1][0]
                    if pos + 1 < len(step_row_indices)
                    else len(rows)
                )
                y0 = rows[r_idx].y1
                y1 = rows[end_idx].y0 - 4.0 if end_idx < len(rows) else region.rect.y1
                slices.append((st, r_idx + 1, end_idx, y0, y1))
        elif current is not None and rows:
            slices.append((current, 0, len(rows), rows[0].y0, region.rect.y1))

        for st, r_start, r_end, y0, y1 in slices:
            if st is None:
                continue
            arts, claimed = _extract_step_art(
                region, y0, y1, step_rects, rows, art_counter
            )
            st.art.extend(arts)
            for row in rows[r_start:r_end]:
                if id(row) in claimed:
                    continue
                txt = row.text.strip()
                if not txt or SCAFFOLDING.fullmatch(txt):
                    continue
                if YES_NO.fullmatch(txt):
                    st.has_yn = True
                    continue
                st.rows.append(row)

    if len(steps) < 2:
        return None

    # Deduplicate step numbers shouldn't occur, but verify unique IDs.
    known = {st.num for st in steps}
    if len(known) != len(steps):
        return None

    # Extract trailing bold question on branching steps and resolve Yes/No & Go-to edges.
    for idx, st in enumerate(steps):
        if st.has_yn:
            q_rows: list[Row] = []
            while st.rows and st.rows[-1].bold:
                q_rows.insert(0, st.rows.pop())
            st.question = _join_lines([r.text.strip() for r in q_rows])

            d = st.depth
            if idx + 1 < len(steps) and steps[idx + 1].depth == d + 1:
                st.no_step = steps[idx + 1].num
            for k in range(idx + 2, len(steps)):
                if steps[k].depth == d:
                    st.yes_step = steps[k].num
                    break
                if steps[k].depth < d:
                    break
            if not st.yes_step or not st.no_step:
                return None
        else:
            joined = _join_lines([r.text.strip() for r in st.rows])
            m_pure = PURE_GOTO.match(joined)
            if m_pure and m_pure.group(1) in known:
                st.goto_step = m_pure.group(1)
                st.pure_redirect = True
            else:
                matches = [
                    m.group(1)
                    for m in GOTO_STEP.finditer(joined)
                    if m.group(1) in known
                ]
                if len(matches) == 1:
                    st.goto_step = matches[0]

    return steps


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        if not line:
            continue
        if not out:
            out = line
        elif out.endswith("-") and not out.endswith(" -") and line[:1].islower():
            out = out[:-1] + line
        else:
            out += " " + line
    return re.sub(r"\s+", " ", out).strip()


def _format_runs_html(rows: list[Row]) -> str:
    """Format a sequence of wrapped rows into inline HTML preserving bold/italic."""
    parts: list[str] = []
    for row in rows:
        runs = B.runs_of(row.spans)
        html = _runs_to_html(runs)
        if not html:
            continue
        if not parts:
            parts.append(html)
        elif (
            parts[-1].endswith("-")
            and not parts[-1].endswith(" -")
            and re.match(r"^(?:<[^>]+>)?[a-z]", html)
        ):
            parts[-1] = parts[-1][:-1] + html
        else:
            parts.append(" " + html)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _runs_to_html(runs: list[B.Run]) -> str:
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
        lead = text[: len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()) :]
        if run.bold:
            core = f"<strong>{core}</strong>"
        if run.italic:
            core = f"<em>{core}</em>"
        out.append(lead + core + trail)
    return "".join(out)


def _strip_prefix_from_row(row: Row, prefix: str) -> Row:
    """Return a copy of row without its leading `prefix` ("• ", "1. ").

    Only the marker's visible characters are counted: the space after it may be a
    gap between spans that `row.text` inserted, which no span contains.
    """
    rem = len("".join(prefix.split()))
    new_spans: list[Span] = []
    for s in row.spans:
        if rem <= 0 and new_spans:
            new_spans.append(s)
            continue
        t = s.text
        stripped = t.lstrip()
        visible = len(stripped.rstrip())
        if visible <= rem:
            rem -= visible
            continue
        cut = len(t) - len(stripped) + rem
        rem = 0
        rest = t[cut:].lstrip()
        if rest:
            new_spans.append(Span(**{**s.__dict__, "text": rest}))
    return Row(new_spans) if new_spans else row


def _link_step_refs(html: str, flow_id: str, known: set[str], ctx) -> str:
    """Link manual cross-references first, then internal `Step NNN` jumps."""
    html = ctx.link(html)
    # Replace bare or PDF-linked "Step NNN [on page P]" when NNN is inside this flowchart.
    tag_re = re.compile(r"(<[^>]+>)")
    out, depth = [], 0
    for token in tag_re.split(html):
        if token.startswith("<"):
            if token.startswith("<a "):
                depth += 1
            elif token == "</a>":
                depth -= 1
            out.append(token)
        elif depth or not token:
            out.append(token)
        else:

            def _sub(m: re.Match) -> str:
                num = m.group(2)
                if num in known:
                    return (
                        f'<a class="diag-step-link" href="#{flow_id}-step-{num}" '
                        f'data-goto-step="{num}">Step {num}</a>'
                    )
                return m.group(0)

            out.append(STEP_REF.sub(_sub, token))
    # Also rewrite `Step NNN <a href="...">on page P</a>` where ctx.link wrapped only `page P`.
    html = "".join(out)
    html = re.sub(
        r'(<a class="diag-step-link"[^>]+>Step \d{3}</a>)\s+on\s+<a[^>]+>page\s+\d{1,3}</a>',
        r"\1",
        html,
    )
    return html


def _render_step_body(
    step: FlowStep, flow_id: str, known: set[str], ctx, title: str
) -> str:
    """Group a step's text rows into paragraphs, bullet/ordered lists, notes, and embedded SVGs."""
    blocks_html: list[str] = []
    # Partition rows into structured groups: ('p' | 'ul' | 'ol' | 'note' | 'or', list[list[Row]])
    items: list[tuple[str, list]] = []

    def push_para(row: Row) -> None:
        if items and items[-1][0] == "p":
            prev_row = items[-1][1][-1]
            dy = row.baseline - prev_row.baseline
            if (
                0 < dy <= 1.6 * max(row.size, prev_row.size)
                and abs(row.x0 - prev_row.x0) <= 6.0
            ):
                items[-1][1].append(row)
                return
        items.append(("p", [row]))

    for row in step.rows:
        txt = row.text.strip()
        if re.fullmatch(r"[-–]\s*or\s*[-–]", txt, re.I):
            items.append(("or", [row]))
            continue
        m_note = NOTE_LEAD.match(txt)
        if m_note:
            items.append(("note", [m_note.group(1), [row]]))
            continue
        if BULLET.match(txt):
            trimmed = _strip_prefix_from_row(row, BULLET.match(txt).group(0))
            if items and items[-1][0] == "ul":
                items[-1][1].append([trimmed])
            else:
                items.append(("ul", [[trimmed]]))
            continue
        m_ord = ORDERED.match(txt)
        if m_ord:
            trimmed = _strip_prefix_from_row(row, m_ord.group(0))
            if items and items[-1][0] == "ol":
                items[-1][1].append([trimmed])
            else:
                items.append(("ol", [[trimmed]]))
            continue
        # Wrapped continuation of a previous note, bullet item, or numbered item.
        if items and items[-1][0] == "note":
            prev_row = items[-1][1][1][-1]
            if (
                0
                < row.baseline - prev_row.baseline
                <= 1.6 * max(row.size, prev_row.size)
                and row.x0 >= prev_row.x0 - 2
            ):
                items[-1][1][1].append(row)
                continue
        if items and items[-1][0] in ("ul", "ol"):
            last_item_rows = items[-1][1][-1]
            prev_row = last_item_rows[-1]
            if (
                0
                < row.baseline - prev_row.baseline
                <= 1.6 * max(row.size, prev_row.size)
                and row.x0 >= prev_row.x0 - 3
            ):
                last_item_rows.append(row)
                continue
        push_para(row)

    for kind, data in items:
        if kind == "p":
            html = _link_step_refs(_format_runs_html(data), flow_id, known, ctx)
            if html:
                blocks_html.append(f"<p>{html}</p>")
        elif kind == "or":
            blocks_html.append('<p class="diag-or">or</p>')
        elif kind == "note":
            label, note_rows = data
            body = _format_runs_html(note_rows)
            # Strip leading "Note:" so we can bold it cleanly.
            body = re.sub(
                rf"^(?:<strong>)?{re.escape(label)}:(?:</strong>)?\s*",
                "",
                body,
                count=1,
                flags=re.I,
            )
            body = _link_step_refs(body, flow_id, known, ctx)
            blocks_html.append(
                f'<div class="callout callout-note"><p><strong>{escape(label)}:</strong> {body}</p></div>'
            )
        elif kind == "ul":
            lis = "\n".join(
                f"<li>{_link_step_refs(_format_runs_html(item_rows), flow_id, known, ctx)}</li>"
                for item_rows in data
            )
            blocks_html.append(f"<ul>\n{lis}\n</ul>")
        elif kind == "ol":
            lis = "\n".join(
                f"<li>{_link_step_refs(_format_runs_html(item_rows), flow_id, known, ctx)}</li>"
                for item_rows in data
            )
            blocks_html.append(f"<ol>\n{lis}\n</ol>")

    # Render any embedded mini-diagrams inside this step as crisp vector figures.
    for art in step.art:
        alt = f"Diagram for {title}, Step {step.num}"
        src, width, height = ctx.art.embedded(art, alt)
        px_w, px_h = round(width * 1.5), round(height * 1.5)
        blocks_html.append(
            f'<figure class="hmm-figure diag-figure" data-diagram-title="{escape(alt)}" '
            f'data-diagram-w="{width:.2f}" data-diagram-h="{height:.2f}">'
            f'<a class="img-full" href="{src}" target="_blank" rel="noopener">'
            f'<img src="{src}" width="{px_w}" height="{px_h}" alt="{escape(alt)}" '
            f'loading="lazy" decoding="async"></a></figure>'
        )

    return "\n".join(blocks_html)


def render_flow(flows: list[B.Flow], ctx, title: str) -> str:
    """Render one or more consecutive Flow blocks as an interactive diagnostic guide,
    falling back to raw inline SVGs if the structure is unrecognized."""
    steps = parse_flow(flows)
    if not steps:
        return "\n".join(
            '<div class="hmm-flow">'
            f'{svg.render(f.region.rect, f.region.drawings, f.region.spans, title=f"Flowchart: {title}")}'
            "</div>"
            for f in flows
        )

    from .manual import slug

    flow_id = ctx.unique(f"flow-{slug(title)}")
    known = {st.num for st in steps}
    start_step = steps[0].num

    rendered_steps: list[str] = []
    for st in steps:
        attrs = [
            f'class="diag-step diag-depth-{min(st.depth, 3)}'
            + (" diag-step-outcome" if not st.has_yn and not st.pure_redirect else "")
            + '"',
            f'id="{flow_id}-step-{st.num}"',
            f'data-step="{st.num}"',
            f'data-depth="{st.depth}"',
        ]
        if st.yes_step:
            attrs.append(f'data-yes="{st.yes_step}"')
        if st.no_step:
            attrs.append(f'data-no="{st.no_step}"')
        if st.goto_step:
            attrs.append(f'data-goto="{st.goto_step}"')
        if st.pure_redirect:
            attrs.append('data-redirect="1"')

        body = _render_step_body(st, flow_id, known, ctx, title)
        question_html = ""
        if st.has_yn:
            # When a note follows the question, the question stays in the step's body.
            if st.question:
                question_html = f'<p class="diag-question">{escape(st.question)}</p>\n'
            question_html += (
                f'<div class="diag-branches">'
                f'<a class="diag-branch diag-branch-yes" href="#{flow_id}-step-{st.yes_step}" '
                f'data-choose="yes" data-target="{st.yes_step}">Yes <span class="diag-branch-target">Step {st.yes_step}</span></a>'
                f'<a class="diag-branch diag-branch-no" href="#{flow_id}-step-{st.no_step}" '
                f'data-choose="no" data-target="{st.no_step}">No <span class="diag-branch-target">Step {st.no_step}</span></a>'
                f"</div>"
            )
        elif st.goto_step and not st.pure_redirect:
            question_html = (
                f'<div class="diag-branches">'
                f'<a class="diag-branch diag-branch-goto" href="#{flow_id}-step-{st.goto_step}" '
                f'data-choose="goto" data-target="{st.goto_step}">Continue to Step {st.goto_step}</a>'
                f"</div>"
            )

        badge_kind = ""
        if not st.has_yn and not st.pure_redirect:
            badge_kind = ' <span class="diag-badge-outcome">Action</span>'

        rendered_steps.append(
            f'<li {" ".join(attrs)}>\n'
            f'<div class="diag-step-head"><span class="diag-step-num">Step {st.num}</span>{badge_kind}</div>\n'
            f'<div class="diag-step-body">\n{body}\n</div>\n'
            f"{question_html}\n"
            f"</li>"
        )

    # Keep the original IBM vector flowchart accessible inside a collapsible archival panel.
    orig_svgs = "\n".join(
        '<div class="hmm-flow">'
        f'{svg.render(f.region.rect, f.region.drawings, f.region.spans, title=f"Original IBM flowchart: {title} (page {i + 1})")}'
        "</div>"
        for i, f in enumerate(flows)
    )
    page_label = "page" if len(flows) == 1 else "pages"

    return (
        f'<div class="diag-flow" id="{flow_id}" data-diag-flow data-start="{start_step}" '
        f'data-title="{escape(title)}">\n'
        f'<div class="diag-toolbar" hidden>\n'
        f'<div class="diag-modes" role="tablist" aria-label="Diagnostic view">\n'
        f'<button type="button" role="tab" aria-selected="true" data-diag-mode="guided">Guided troubleshooter</button>\n'
        f'<button type="button" role="tab" aria-selected="false" data-diag-mode="all">All {len(steps)} steps</button>\n'
        f'<button type="button" role="tab" aria-selected="false" data-diag-mode="diagram">Original diagram</button>\n'
        f"</div>\n"
        f"</div>\n"
        f'<div class="diag-wizard" hidden aria-live="polite"></div>\n'
        f'<ol class="diag-steps">\n' + "\n".join(rendered_steps) + "\n</ol>\n"
        f'<details class="diag-original">\n'
        f"<summary>Original IBM flowchart diagram ({len(flows)} {page_label})</summary>\n"
        f'<div class="diag-original-body">\n{orig_svgs}\n</div>\n'
        f"</details>\n"
        f"</div>"
    )
