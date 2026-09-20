"""Write PDF vector art as compact SVG for the site's dark theme.

Paths keep the manual's drawing order (white fills hide the lines behind
them), with consecutive paths of the same style merged into one element.
Colours are recast as a negative between the page background and its text
colour: black ink becomes light ink, white fills become the background, and
greys keep their place in between. Text keeps its PDF position and width
(``textLength``), so labels and callout numbers land where IBM put them
whatever font the browser substitutes.
"""

from __future__ import annotations

from html import escape

import fitz

from .pdf import Span

FONT = "Helvetica,Arial,sans-serif"
BACKGROUND = (26, 26, 26)  # --thinkpad-black, behind every reference section
INK = (240, 240, 240)  # --text-primary


def _num(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _shade(r: float, g: float, b: float) -> str:
    """A PDF colour (0..1 channels) as its dark-theme equivalent."""
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    # IBM's black ink is #231f20; stretch it to full-strength light ink.
    weight = min(1.0, (1.0 - luminance) / 0.86)
    return "#" + "".join(
        f"{round(p + weight * (i - p)):02x}" for p, i in zip(BACKGROUND, INK)
    )


PAPER_HEX = _shade(1, 1, 1)
INK_HEX = _shade(0, 0, 0)


def _colour(rgb) -> str | None:
    if rgb is None:
        return None
    return _shade(*rgb[:3])


def _int_colour(value: int) -> str:
    return _shade(
        (value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255
    )


def _tenths(value: int) -> str:
    """A coordinate held in tenths of a point, as the shortest SVG number."""
    sign = "-" if value < 0 else ""
    whole, frac = divmod(abs(value), 10)
    if frac == 0:
        return f"{sign}{whole}"
    return f"{sign}{whole if whole else ''}.{frac}"


def _join(values: list[int]) -> str:
    out = ""
    for value in values:
        text = _tenths(value)
        if out and not text.startswith("-"):
            out += " "
        out += text
    return out


class _Path:
    """Path data with relative commands; positions are rounded to 0.1 pt
    before differencing, so rounding never accumulates along a path."""

    def __init__(self, ox: float, oy: float):
        self.ox, self.oy = ox, oy
        self.parts: list[str] = []
        self.point: tuple[int, int] | None = None
        self.start: tuple[int, int] | None = None

    def _q(self, p) -> tuple[int, int]:
        return round((p.x - self.ox) * 10), round((p.y - self.oy) * 10)

    def move(self, p) -> None:
        q = self._q(p)
        if self.point != q:
            self.parts.append("M" + _join(list(q)))
            self.point = self.start = q

    def _rel(self, q: tuple[int, int]) -> list[int]:
        return [q[0] - self.point[0], q[1] - self.point[1]]

    def add(self, item) -> None:
        kind = item[0]
        if kind == "l":
            self.move(item[1])
            q = self._q(item[2])
            self.parts.append("l" + _join(self._rel(q)))
            self.point = q
        elif kind == "c":
            self.move(item[1])
            points = [self._q(p) for p in item[2:5]]
            self.parts.append("c" + _join([v for q in points for v in self._rel(q)]))
            self.point = points[-1]
        elif kind == "re":
            r = item[1]
            a, b = self._q(r.tl), self._q(r.br)
            self.parts.append(
                f"M{_join(list(a))}h{_tenths(b[0] - a[0])}v{_tenths(b[1] - a[1])}"
                f"h{_tenths(a[0] - b[0])}z"
            )
            self.point = self.start = a
        elif kind == "qu":
            q = item[1]
            pts = [self._q(p) for p in (q.ul, q.ur, q.lr, q.ll)]
            self.parts.append("M" + _join(list(pts[0])))
            self.point = pts[0]
            for pt in pts[1:]:
                self.parts.append("l" + _join(self._rel(pt)))
                self.point = pt
            self.parts.append("z")
            self.point = self.start = pts[0]

    def close(self) -> None:
        self.parts.append("z")
        self.point = self.start


def _style(drawing: dict) -> tuple:
    kind = drawing.get("type", "s")
    fill = _colour(drawing.get("fill")) if "f" in kind else None
    stroke = _colour(drawing.get("color")) if "s" in kind else None
    width = round(drawing.get("width") or 0, 2) if stroke else 0
    dashes = drawing.get("dashes") if stroke else None
    if dashes and dashes.startswith("[]"):
        dashes = None
    even_odd = bool(drawing.get("even_odd")) if fill else False
    opacity = drawing.get("fill_opacity") if fill else None
    return fill, stroke, width, dashes, even_odd, opacity


def _attributes(style: tuple) -> str:
    fill, stroke, width, dashes, even_odd, opacity = style
    attrs = [f'fill="{fill or "none"}"']
    if stroke:
        attrs.append(f'stroke="{stroke}"')
        attrs.append(f'stroke-width="{_num(max(width, 0.25))}"')
        if dashes:
            pattern = dashes.strip()[1:].split("]")[0].strip()
            if pattern:
                attrs.append(
                    f'stroke-dasharray="{" ".join(_num(float(v)) for v in pattern.split())}"'
                )
    if even_odd:
        attrs.append('fill-rule="evenodd"')
    if opacity is not None and opacity < 0.99:
        attrs.append(f'fill-opacity="{_num(opacity)}"')
    return " ".join(attrs)


def _text(span: Span, ox: float, oy: float) -> str:
    text = span.callout if span.callout else span.text.strip()
    if not text:
        return ""
    weight = ' font-weight="bold"' if span.bold else ""
    style = ' font-style="italic"' if span.italic else ""
    x = span.x0 - ox
    if span.callout:
        # Reverse-video marker: a light box with a dark number on this theme.
        return (
            f'<rect x="{_num(x)}" y="{_num(span.y0 - oy + 0.8)}" width="{_num(span.x1 - span.x0)}" '
            f'height="{_num(span.y1 - span.y0 - 1.6)}" fill="{INK_HEX}"/>'
            f'<text x="{_num(span.cx - ox)}" y="{_num(span.baseline - oy - 0.6)}" '
            f'font-size="{_num(span.size * 0.9)}" font-weight="bold" fill="{PAPER_HEX}" '
            f'text-anchor="middle">{escape(text)}</text>'
        )
    lead = len(span.text) - len(span.text.lstrip())
    if lead and len(span.text) > 0:
        x += (span.x1 - span.x0) * lead / len(span.text)
    width = (
        span.x1 - span.x0 - ((span.x1 - span.x0) * lead / len(span.text) if lead else 0)
    )
    fit = ""
    if len(text) > 1 and width > 0:
        fit = f' textLength="{_num(width)}" lengthAdjust="spacingAndGlyphs"'
    colour = _int_colour(span.color)
    fill = "" if colour == INK_HEX else f' fill="{colour}"'
    return (
        f'<text x="{_num(x)}" y="{_num(span.baseline - oy)}" font-size="{_num(span.size)}"'
        f"{weight}{style}{fill}{fit}>{escape(text)}</text>"
    )


def render(
    rect: fitz.Rect,
    drawings: list[dict],
    spans: list[Span],
    pad: float = 2.0,
    title: str | None = None,
) -> str:
    """One standalone SVG document for the region `rect` (PDF points).

    Fixed `width`/`height` attributes are intentionally omitted so browsers
    scale the vector art sharply to any viewport or zoom level instead of
    rasterizing it at the small 72-dpi PDF point dimensions. HTML `<img>`
    elements carry explicit pixel dimensions for layout stability.
    """
    box = fitz.Rect(rect) + (-pad, -pad, pad, pad)
    ox, oy = box.x0, box.y0
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_num(box.width)} {_num(box.height)}" '
        f'preserveAspectRatio="xMidYMid meet" role="img"'
        f'{f" aria-label=\"{escape(title)}\"" if title else ""}>'
    ]
    out.append(f'<rect width="100%" height="100%" fill="{PAPER_HEX}"/>')
    out.append(
        f'<g stroke-linecap="round" stroke-linejoin="round" font-family="{FONT}" fill="{INK_HEX}">'
    )
    current, parts = None, []

    def flush():
        if current is not None and parts:
            out.append(f'<path {_attributes(current)} d="{"".join(parts)}"/>')

    for drawing in drawings:
        style = _style(drawing)
        if style[0] is None and style[1] is None:
            continue
        fill = drawing.get("fill")
        if (
            drawing.get("type") == "f"
            and fill
            and min(fill[:3]) > 0.99
            and drawing["rect"].contains(box)
        ):
            continue  # a page-sized white background
        path = _Path(ox, oy)
        for item in drawing["items"]:
            path.add(item)
        if drawing.get("closePath"):
            path.close()
        if style != current:
            flush()
            current, parts = style, []
        parts.extend(path.parts)
    flush()
    for span in sorted(spans, key=lambda s: (s.baseline, s.x0)):
        if span.horizontal:
            out.append(_text(span, ox, oy))
    out.append("</g></svg>")
    return "".join(out)
