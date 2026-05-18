"""Turn callout diagrams into normalised feature placements.

The side and rear elevations are the useful case: IBM drew them as true
orthographic views with the callout markers in a single row directly beneath
the features they label, numbered left to right. That means a marker's x
position *is* its feature's position along that face, and the marker's rank
along the row *is* its callout number - so these views yield placements without
recognising a single digit.

Views where the markers scatter (the deck views, board layouts) still need
glyph matching to pair a marker with its number, and are reported as
`unresolved` rather than guessed at.

    python -m tools.reconcile_parts.placements
    python -m tools.reconcile_parts.placements --mt 2630
    python -m tools.reconcile_parts.placements --write
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .callouts import IMAGES_DIR, detect_markers

LOCATIONS_PATH = Path("tools/locations.json")
OUT_PATH = Path("tools/placements.json")

# Which chassis face each drawing looks at. "front" is the open machine seen
# from the front, which in model space is the deck rather than the front edge.
VIEW_TO_FACE = {
    "front": "top",
    "rear": "rear",
    "left": "left",
    "right": "right",
    "bottom": "bottom",
    "top": "top",
}
# Markers count as one row when their centres fall within this fraction of a
# marker height of each other.
ROW_TOLERANCE = 0.9


def _rows(markers):
    """Group markers into horizontal bands."""
    if not markers:
        return []
    tol = max(3.0, ROW_TOLERANCE * max(m["h"] for m in markers))
    bands = []
    for m in sorted(markers, key=lambda m: m["cy"]):
        if bands and abs(m["cy"] - bands[-1][-1]["cy"]) <= tol:
            bands[-1].append(m)
        else:
            bands.append([m])
    return bands


def choose_markers(markers, expected):
    """Pick the subset of detections that best matches the expected count."""
    if len(markers) == expected:
        return markers, "exact"
    bands = _rows(markers)
    for band in sorted(bands, key=len, reverse=True):
        if len(band) == expected:
            return band, "row"
    if len(markers) > expected:
        best = sorted(markers, key=lambda m: -m["score"])[:expected]
        return best, "top-fill"
    return markers, "short"


def place_figure(image_name, callouts):
    """Return placements for one figure, or a reason it could not be resolved."""
    path = IMAGES_DIR / image_name
    if not path.exists():
        return None, "missing-image"

    det = detect_markers(path)
    chosen, how = choose_markers(det["markers"], len(callouts))
    if len(chosen) != len(callouts):
        return None, f"count {len(chosen)} != {len(callouts)}"

    bands = _rows(chosen)
    if len(bands) != 1:
        # Scattered markers cannot be ordered without reading their numerals.
        return None, f"markers span {len(bands)} rows"

    ordered = sorted(chosen, key=lambda m: m["cx"])
    placements = []
    for callout, marker in zip(sorted(callouts, key=lambda c: c["index"]), ordered):
        placements.append({
            "index": callout["index"],
            "label": callout["label"],
            "u": round(marker["cx"] / det["width"], 4),
            "markerV": round(marker["cy"] / det["height"], 4),
            "source": how,
        })
    return placements, None


def build(only=None):
    data = json.loads(LOCATIONS_PATH.read_text(encoding="utf-8"))
    resolved, unresolved = [], []

    for page in data["pages"]:
        if only and page["mt"] != only:
            continue
        for fig in page["figures"]:
            face = VIEW_TO_FACE.get(fig["view"])
            if not face or not fig["images"]:
                continue
            image = Path(fig["images"][0]).name
            placements, why = place_figure(image, fig["callouts"])
            record = {
                "mt": page["mt"],
                "section": fig["section"],
                "view": fig["view"],
                "face": face,
                "image": image,
                "count": len(fig["callouts"]),
            }
            if placements:
                record["placements"] = placements
                resolved.append(record)
            else:
                record["reason"] = why
                unresolved.append(record)
    return resolved, unresolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mt", help="restrict to one machine type")
    parser.add_argument("--write", action="store_true", help=f"write {OUT_PATH}")
    args = parser.parse_args()

    resolved, unresolved = build(args.mt)

    for rec in resolved:
        print(f"\n{rec['mt']} {rec['section']} -> {rec['face']} face "
              f"({rec['image']}, {rec['count']} callouts)")
        for p in rec["placements"]:
            print(f"   {p['index']:>3}  u={p['u']:.3f}  {p['label'][:60]}")

    if unresolved:
        print("\nunresolved:")
        for rec in unresolved:
            print(f"   {rec['mt']:<6}{rec['section']:<34}{rec['view']:<8}"
                  f"n={rec['count']:<3} {rec['reason']}")

    total = len(resolved) + len(unresolved)
    placed = sum(len(r["placements"]) for r in resolved)
    print(f"\n{len(resolved)}/{total} external views resolved, {placed} features placed")

    if args.write:
        OUT_PATH.write_text(
            json.dumps({"resolved": resolved, "unresolved": unresolved},
                       indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
