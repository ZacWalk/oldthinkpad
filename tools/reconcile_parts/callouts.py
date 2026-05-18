"""Locate the numbered callout markers in the corpus diagrams.

IBM drew every callout the same way: a solid dark box with a reversed numeral,
uniformly 12 px tall in these captures, ~10 px wide for one digit and ~19 px for
two. That regularity makes them findable, which turns a picture into data - the
marker positions are what convert a Locations list into placed 3D features.

Connected components alone are not enough: on many figures the marker touches
its leader line and merges into the whole drawing. So this scans for windows
that look like a marker (dark, solid-edged, with white pixels inside) using a
summed-area table, then suppresses overlaps.

Counting markers also independently validates ``locations.py``: if a figure's
list says 12 features, the drawing should carry 12 markers.

    python -m tools.reconcile_parts.callouts --verify
    python -m tools.reconcile_parts.callouts --image 5f96b087620d.gif
    python -m tools.reconcile_parts.callouts --dump 5f96b087620d.gif
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

IMAGES_DIR = Path("web/static/images/parts")
LOCATIONS_PATH = Path("tools/locations.json")
DUMP_DIR = Path("tmp/callout-dumps")

DARK = 128
# Marker geometry measured across the corpus; see module docstring.
HEIGHTS = (11, 12, 13)
WIDTHS = (9, 10, 11, 12, 17, 18, 19, 20, 21, 22)

MIN_FILL = 0.52
MAX_FILL = 0.93
MIN_BORDER = 0.85
MAX_INTERIOR = 0.88
# One drawing renders every marker identically, so a wide gap in the fill
# distribution separates real markers from drawing features that merely look
# boxy. Absolute thresholds cannot: figures are captured at different weights.
FILL_GAP = 0.06
# Likewise for digit count - a one-digit marker is far narrower than a
# two-digit one in the same figure, but a big figure's single digit can be
# wider than a small figure's pair.
WIDTH_RATIO = 1.35
# The dense side of a fill split must still hold most detections.
MIN_KEPT_FRACTION = 0.5


class Integral:
    """Summed-area table over a dark/light mask."""

    def __init__(self, image: Image.Image):
        gray = image.convert("L")
        self.w, self.h = gray.size
        px = gray.load()
        stride = self.w + 1
        table = [0] * (stride * (self.h + 1))
        for y in range(self.h):
            row = 0
            base = (y + 1) * stride
            prev = y * stride
            for x in range(self.w):
                row += 1 if px[x, y] < DARK else 0
                table[base + x + 1] = table[prev + x + 1] + row
        self.table = table
        self.stride = stride

    def count(self, x0, y0, x1, y1):
        """Dark pixels in the half-open box [x0,x1) x [y0,y1)."""
        t, s = self.table, self.stride
        return (t[y1 * s + x1] - t[y0 * s + x1]
                - t[y1 * s + x0] + t[y0 * s + x0])


def _looks_like_marker(ii, x, y, w, h):
    area = w * h
    fill = ii.count(x, y, x + w, y + h) / area
    if not (MIN_FILL <= fill <= MAX_FILL):
        return False

    inner_w, inner_h = w - 4, h - 4
    if inner_w < 2 or inner_h < 2:
        return False
    interior = ii.count(x + 2, y + 2, x + 2 + inner_w, y + 2 + inner_h)
    if interior / (inner_w * inner_h) > MAX_INTERIOR:
        return False

    ring = ii.count(x, y, x + w, y + h) - ii.count(x + 1, y + 1, x + w - 1, y + h - 1)
    ring_area = area - (w - 2) * (h - 2)
    return ring / ring_area >= MIN_BORDER


def _split_on_fill_gap(markers):
    """Keep the densest cluster when fill is clearly bimodal.

    Guarded: a genuine marker set can itself spread in fill, so only split when
    the dense side still holds most of the detections. Without this, figures
    whose markers legitimately vary get culled down to one or two.
    """
    if len(markers) < 6:
        return markers
    ordered = sorted(markers, key=lambda m: m["score"])
    best_gap, best_at = 0.0, None
    for i in range(1, len(ordered)):
        gap = ordered[i]["score"] - ordered[i - 1]["score"]
        if gap > best_gap:
            best_gap, best_at = gap, i
    if best_gap < FILL_GAP or best_at is None:
        return markers
    if (len(ordered) - best_at) < MIN_KEPT_FRACTION * len(ordered):
        return markers
    keep = set(id(m) for m in ordered[best_at:])
    return [m for m in markers if id(m) in keep]


def _assign_digits(markers):
    """Label each marker one- or two-digit relative to this figure's own scale."""
    if not markers:
        return
    narrowest = min(m["w"] for m in markers)
    for m in markers:
        m["digits"] = 2 if m["w"] / narrowest >= WIDTH_RATIO else 1


def detect_markers(path: Path):
    image = Image.open(path)
    ii = Integral(image)
    found = []
    for h in HEIGHTS:
        for w in WIDTHS:
            for y in range(0, ii.h - h + 1):
                for x in range(0, ii.w - w + 1):
                    if _looks_like_marker(ii, x, y, w, h):
                        found.append({
                            "x": x, "y": y, "w": w, "h": h,
                            "score": ii.count(x, y, x + w, y + h) / (w * h),
                        })

    # Prefer the widest, densest window over each marker.
    found.sort(key=lambda m: (-m["w"] * m["h"], -m["score"]))
    kept = []
    for cand in found:
        if any(_overlaps(cand, k) for k in kept):
            continue
        kept.append(cand)

    kept = _split_on_fill_gap(kept)
    _assign_digits(kept)
    for m in kept:
        m["cx"] = m["x"] + m["w"] / 2
        m["cy"] = m["y"] + m["h"] / 2
        m["u"] = round(m["cx"] / ii.w, 4)
        m["v"] = round(m["cy"] / ii.h, 4)
    kept.sort(key=lambda m: (m["y"], m["x"]))
    return {"width": ii.w, "height": ii.h, "markers": kept}


def _overlaps(a, b):
    return not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
                or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def expected_shape(count: int):
    """How many one- and two-digit markers a list of `count` callouts implies."""
    return min(count, 9), max(0, count - 9)


def _load_locations():
    if not LOCATIONS_PATH.exists():
        raise SystemExit(f"{LOCATIONS_PATH} missing - run locations.py --write first")
    return json.loads(LOCATIONS_PATH.read_text(encoding="utf-8"))


def _verify(args):
    data = _load_locations()
    rows = []
    for name, rec in sorted(data["byImage"].items()):
        path = IMAGES_DIR / name
        if not path.exists():
            rows.append((name, rec, None))
            continue
        rows.append((name, rec, detect_markers(path)))

    exact = close = 0
    print(f"{'image':<20}{'view':<12}{'list':>5}{'found':>6}{'1d':>4}{'2d':>4}  status")
    for name, rec, det in rows:
        listed = len(rec["callouts"])
        if det is None:
            print(f"{name:<20}{rec['view']:<12}{listed:>5}{'-':>6}          MISSING IMAGE")
            continue
        found = len(det["markers"])
        ones = sum(1 for m in det["markers"] if m["digits"] == 1)
        twos = found - ones
        exp_ones, exp_twos = expected_shape(listed)
        if found == listed and (ones, twos) == (exp_ones, exp_twos):
            status = "exact"
            exact += 1
        elif abs(found - listed) <= 1:
            status = f"off-by-{found - listed:+d} (expect {exp_ones}x1d {exp_twos}x2d)"
            close += 1
        else:
            status = f"MISMATCH (expect {exp_ones}x1d {exp_twos}x2d)"
        print(f"{name:<20}{rec['view']:<12}{listed:>5}{found:>6}{ones:>4}{twos:>4}  {status}")

    total = sum(1 for _, _, d in rows if d is not None)
    print(f"\n{exact}/{total} figures match their callout list exactly; "
          f"{close} within one marker")


def _dump(name: str):
    path = IMAGES_DIR / name
    det = detect_markers(path)
    image = Image.open(path).convert("RGB").resize(
        (det["width"] * 2, det["height"] * 2), Image.NEAREST)
    draw = ImageDraw.Draw(image)
    for i, m in enumerate(det["markers"], start=1):
        draw.rectangle(
            [m["x"] * 2 - 2, m["y"] * 2 - 2,
             (m["x"] + m["w"]) * 2 + 2, (m["y"] + m["h"]) * 2 + 2],
            outline=(230, 30, 60), width=2,
        )
        draw.text((m["x"] * 2 - 2, m["y"] * 2 - 14), str(i), fill=(230, 30, 60))
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    out = DUMP_DIR / f"{Path(name).stem}.png"
    image.save(out)
    print(f"{len(det['markers'])} markers -> {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true",
                        help="compare marker counts against locations.json")
    parser.add_argument("--image", help="detect markers in one image")
    parser.add_argument("--dump", help="write an annotated copy of one image")
    args = parser.parse_args()

    if args.dump:
        _dump(args.dump)
    elif args.image:
        det = detect_markers(IMAGES_DIR / args.image)
        print(f"{args.image}  {det['width']}x{det['height']}  "
              f"{len(det['markers'])} markers")
        for i, m in enumerate(det["markers"], start=1):
            print(f"   {i:>3}  {m['w']:>2}x{m['h']:<2} digits={m['digits']} "
                  f"u={m['u']:.3f} v={m['v']:.3f}")
    else:
        _verify(args)


if __name__ == "__main__":
    main()
