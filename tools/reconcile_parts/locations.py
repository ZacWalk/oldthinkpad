"""Extract the Locations/view callout tables from the corpus.

Every machine page carries one or more figures pairing a callout diagram with a
numbered list of what each callout points at. Those lists are the only
machine-readable statement of which external features a machine has, so they
seed the 3D model specs.

The corpus states the same thing three different ways:

  ol          a clean ``<ol><li>`` list; the index is the item's position
  strong-p    ``<p><strong>N</strong> Label</p>``; the index is explicit
  mixed       an ``<ol>`` that runs out partway, continued as strong-p

A fourth case is damage rather than a dialect: on some pages the capture nested
items 3..N inside item 2 as a ``<ul>``, destroying the numbering. Document order
survived, so flattening depth-first and renumbering recovers the original
sequence - see ``--check`` for the cross-page evidence.

    python -m tools.reconcile_parts.locations
    python -m tools.reconcile_parts.locations --page 9546
    python -m tools.reconcile_parts.locations --check
    python -m tools.reconcile_parts.locations --write
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

PARTS_DIR = Path("web/templates/parts")
OUT_PATH = Path("tools/locations.json")

VIEW_HINT = re.compile(r"(view|location)", re.I)
NUMBERED = re.compile(r"^\d{1,2}$")
NOTE_PREFIX = re.compile(r"^\s*(note|notes)\b\s*:?", re.I)
# A clause appended to a label that qualifies it rather than naming a feature.
NOTE_TAIL = re.compile(
    r"^(note|notes|not all|model\s+\d|the model|see\b|this connector)", re.I)
TAIL_SPLIT = re.compile(r"\s+[\u2014\u2013-]\s+")
# ``<p>1 Latches</p>`` - a callout with no markup at all. The negative lookahead
# rejects prose like "1 = Brown wire" and "2 of 3".
BARE_NUMBERED = re.compile(r"^(\d{1,2})\s+(?![=:]|of\b)(.+)$", re.S)
# Callout labels are short noun phrases. Numbered procedure steps are sentences
# starting with an instruction, and those sections also carry images - so title
# keywords alone cannot tell a Locations figure from a removal procedure.
STEP_VERBS = re.compile(
    r"^(remove|replace|install|disconnect|reconnect|connect|loosen|tighten|"
    r"turn|press|push|pull|lift|open|close|set|go|check|make|do|unplug|power|"
    r"slide|insert|hold|place|align|route|apply|reassemble|see|if|when|repeat|"
    r"using|attach|detach|release|pry|grasp|verify|ensure|note|read|run|start|"
    r"select|type|enter|choose|click|position|rotate|unlock|lock)\b", re.I)
MAX_LABEL_WORDS = 8
# The busiest drawing in the corpus carries 19 callouts; a longer numbered list
# beside an image is an index of procedures, not a figure legend.
MAX_CALLOUTS = 26

# Ordered: the first match wins, so the specific board views beat the generic
# "front/rear" words that also appear in board captions.
VIEW_PATTERNS = [
    ("board", re.compile(r"system board|dc[- ]?dc|interposer|processor card|"
                         r"connector card|planar", re.I)),
    ("bottom", re.compile(r"bottom", re.I)),
    ("left", re.compile(r"left\s*side|left\s*view", re.I)),
    ("right", re.compile(r"right\s*side|right\s*view", re.I)),
    ("rear", re.compile(r"rear|back", re.I)),
    ("front", re.compile(r"front", re.I)),
    ("top", re.compile(r"top", re.I)),
]


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def _strip_note_tail(label: str) -> str:
    """Drop a trailing qualifier so 'Headphone Jack - Not all models...' matches
    the same label captured without its note."""
    parts = TAIL_SPLIT.split(label)
    kept = [parts[0]]
    for part in parts[1:]:
        if NOTE_TAIL.match(part):
            break
        kept.append(part)
    return " \u2014 ".join(kept).strip(" .")


def _label_of_li(li) -> str:
    """First meaningful line of a list item, ignoring notes and sub-lists."""
    for child in li.children:
        if getattr(child, "name", None) in ("ul", "ol"):
            break
        if getattr(child, "name", None) == "p":
            text = _text(child)
            if text and not NOTE_PREFIX.match(text):
                return _strip_note_tail(text)
        elif not getattr(child, "name", None):
            text = re.sub(r"\s+", " ", str(child)).strip()
            if text:
                return _strip_note_tail(text)
    # Fall back to the item's own text minus anything from a nested list on.
    clone = li.__copy__()
    for sub in clone.find_all(["ul", "ol"]):
        sub.decompose()
    text = _text(clone)
    return "" if NOTE_PREFIX.match(text) else _strip_note_tail(text)


def _flatten_items(container, out, depth=0):
    """Depth-first walk of a possibly mis-nested list, preserving document order."""
    for li in container.find_all("li", recursive=False):
        label = _label_of_li(li)
        if label:
            out.append({"label": label, "depth": depth})
        for sub in li.find_all(["ul", "ol"], recursive=False):
            _flatten_items(sub, out, depth + 1)


def _strong_paragraph_items(body):
    """``<p><strong>N</strong> Label</p>`` entries, in document order."""
    items = []
    for p in body.find_all("p"):
        strong = p.find("strong")
        if not strong or not NUMBERED.match(strong.get_text(strip=True)):
            continue
        clone = p.__copy__()
        first = clone.find("strong")
        index = int(first.get_text(strip=True))
        first.decompose()
        label = _strip_note_tail(_text(clone))
        if label:
            items.append({"index": index, "label": label})
    return items


def _bare_numbered_items(body):
    """``<p>N Label</p>`` entries, in document order."""
    items = []
    for p in body.find_all("p"):
        if p.find("strong") or p.find("img"):
            continue
        match = BARE_NUMBERED.match(_text(p))
        if not match:
            continue
        label = _strip_note_tail(match.group(2).strip())
        if label:
            items.append({"index": int(match.group(1)), "label": label})
    return items


def _caption(body) -> str:
    """Leading bold caption, e.g. 'System - Front View (750, 750Cx, ...)'."""
    for p in body.find_all("p", recursive=False):
        strong = p.find("strong")
        if strong and not NUMBERED.match(strong.get_text(strip=True)):
            return _text(strong)
    return ""


def _classify_view(*texts) -> str:
    blob = " ".join(t for t in texts if t)
    for name, pattern in VIEW_PATTERNS:
        if pattern.search(blob):
            return name
    return "unspecified"


def _looks_like_callouts(callouts, has_image: bool) -> bool:
    """Reject numbered procedure steps that also sit beside a figure."""
    if not has_image or not 2 <= len(callouts) <= MAX_CALLOUTS:
        return False
    labels = [c["label"] for c in callouts]
    # A shredded list leaves stubs like "(" behind; a legend never does.
    if any(len(label.strip()) < 3 for label in labels):
        return False
    long_labels = sum(1 for label in labels
                      if len(label.split()) > MAX_LABEL_WORDS)
    if long_labels > 0.15 * len(labels):
        return False
    imperative = sum(1 for label in labels if STEP_VERBS.match(label))
    return imperative <= len(labels) // 4


def extract_section(article):
    """Return a figure record for one article, or None if it carries no callouts."""
    body = article.find("div", class_="page-body")
    if not body:
        return None

    heading = article.find("h3")
    title = _text(heading).rstrip("#").strip() if heading else ""
    section_id = article.get("id", "")
    named_view = bool(VIEW_HINT.search(section_id) or VIEW_HINT.search(title))

    ordered = []
    max_depth = 0
    for ol in body.find_all("ol", recursive=False):
        _flatten_items(ol, ordered)
    if ordered:
        max_depth = max(i["depth"] for i in ordered)

    strong_items = _strong_paragraph_items(body)
    bare_items = _bare_numbered_items(body)
    if not ordered and not strong_items and not bare_items:
        return None

    shapes = []
    if ordered:
        shapes.append("ol")
    if strong_items:
        shapes.append("strong-p")
    if bare_items:
        shapes.append("bare-p")
    shape = "+".join(shapes)

    callouts = [{"index": n, "label": item["label"]}
                for n, item in enumerate(ordered, start=1)]
    seen = {c["index"] for c in callouts}
    for item in strong_items + bare_items:
        if item["index"] in seen:
            continue
        callouts.append(item)
        seen.add(item["index"])
    callouts.sort(key=lambda c: c["index"])

    caption = _caption(body)
    images = [img.get("src", "") for img in body.find_all("img")]
    if not named_view and not _looks_like_callouts(callouts, bool(images)):
        return None

    indices = [c["index"] for c in callouts]
    gaps = [n for n in range(1, max(indices) + 1) if n not in seen] if indices else []

    return {
        "section": section_id,
        "title": title,
        "caption": caption,
        "view": _classify_view(caption, title, section_id),
        "namedView": named_view,
        "shape": shape,
        "renumbered": max_depth > 0,
        "maxNesting": max_depth,
        "images": images,
        "callouts": callouts,
        "gaps": gaps,
    }


def extract_page(path: Path):
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    heading = soup.find("h1")
    figures = []
    for article in soup.find_all("article", class_="doc-section"):
        record = extract_section(article)
        if record:
            figures.append(record)
    return {
        "mt": path.stem,
        "model": _text(heading) if heading else path.stem,
        "figures": figures,
    }


def extract_all():
    return [extract_page(p) for p in sorted(PARTS_DIR.glob("*.html"))]


def _report(pages, only=None):
    total_callouts = 0
    with_data = 0
    for page in pages:
        if only and page["mt"] != only:
            continue
        if not page["figures"]:
            continue
        with_data += 1
        print(f"\n{page['mt']}  {page['model']}")
        for fig in page["figures"]:
            total_callouts += len(fig["callouts"])
            flags = []
            if fig["renumbered"]:
                flags.append(f"RENUMBERED(depth {fig['maxNesting']})")
            if fig["gaps"]:
                flags.append(f"GAPS {fig['gaps']}")
            if not fig["images"]:
                flags.append("NO-IMAGE")
            print(f"  {fig['section']:<38} {fig['view']:<12} {fig['shape']:<9} "
                  f"n={len(fig['callouts']):<3} {' '.join(flags)}")
            if only:
                for c in fig["callouts"]:
                    print(f"        {c['index']:>3}  {c['label'][:88]}")

    if not only:
        missing = [p["mt"] for p in pages if not p["figures"]]
        print(f"\n{with_data}/{len(pages)} pages carry callout figures; "
              f"{total_callouts} callouts total")
        print(f"no figures: {', '.join(missing) or 'none'}")

        by_view = collections.Counter(
            f["view"] for p in pages for f in p["figures"])
        by_shape = collections.Counter(
            f["shape"] for p in pages for f in p["figures"])
        print("views:  " + "  ".join(f"{k}={v}" for k, v in by_view.most_common()))
        print("shapes: " + "  ".join(f"{k}={v}" for k, v in by_shape.most_common()))


def consensus_by_image(pages):
    """Majority reading of every figure, keyed by its diagram image.

    The corpus reuses one figure across sibling machines, so copies of the same
    GIF must describe the same drawing. Where they disagree the majority is the
    repair target and the minority is capture damage.
    """
    by_image = collections.defaultdict(list)
    for page in pages:
        for fig in page["figures"]:
            for img in fig["images"]:
                by_image[Path(img).name].append((page["mt"], fig))

    out = {}
    for img, uses in by_image.items():
        signatures = collections.Counter(
            tuple((c["index"], c["label"]) for c in fig["callouts"])
            for _, fig in uses
        )
        winner, votes = signatures.most_common(1)[0]
        out[img] = {
            "callouts": [{"index": i, "label": t} for i, t in winner],
            "view": uses[0][1]["view"],
            "copies": [{"mt": mt, "section": fig["section"],
                        "agrees": tuple((c["index"], c["label"])
                                        for c in fig["callouts"]) == winner}
                       for mt, fig in uses],
            "votes": votes,
            "readings": len(signatures),
        }
    return out


def _check(pages):
    """Validate extraction against the shared-image invariant."""
    consensus = consensus_by_image(pages)
    shared = {k: v for k, v in consensus.items() if len(v["copies"]) > 1}
    agree = sum(1 for v in shared.values() if v["readings"] == 1)

    for img, rec in sorted(shared.items()):
        if rec["readings"] == 1:
            continue
        print(f"\n{img}: {rec['readings']} readings across {len(rec['copies'])} copies")
        want = {c["index"]: c["label"] for c in rec["callouts"]}
        for copy in rec["copies"]:
            tag = "majority" if copy["agrees"] else "MINORITY"
            print(f"   {copy['mt']} {copy['section']:<32} {tag}")
        for page in pages:
            for fig in page["figures"]:
                if img not in [Path(i).name for i in fig["images"]]:
                    continue
                got = {c["index"]: c["label"] for c in fig["callouts"]}
                if got == want:
                    continue
                for idx in sorted(set(want) | set(got)):
                    if want.get(idx) != got.get(idx):
                        print(f"      {idx:>3}  majority={want.get(idx)!r} "
                              f"{page['mt']}={got.get(idx)!r}")

    print(f"\n{agree}/{len(shared)} shared figures agree across all copies "
          f"({len(shared)} of {len(consensus)} images are shared)")

    # Machines that share only one figure are more likely a mis-capture than
    # genuine reuse; sibling machines in one manual share many.
    pair_counts = collections.Counter()
    for rec in shared.values():
        mts = sorted({c["mt"] for c in rec["copies"]})
        for i, a in enumerate(mts):
            for b in mts[i + 1:]:
                pair_counts[(a, b)] += 1
    print("\nfigures shared per machine pair:")
    for (a, b), n in sorted(pair_counts.items(), key=lambda kv: -kv[1]):
        flag = "  <- verify, single shared figure" if n == 1 else ""
        print(f"   {a} + {b}: {n}{flag}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", help="report one machine type in full")
    parser.add_argument("--check", action="store_true",
                        help="validate renumbering against undamaged copies")
    parser.add_argument("--write", action="store_true",
                        help=f"write {OUT_PATH}")
    args = parser.parse_args()

    pages = extract_all()
    if args.check:
        _check(pages)
    else:
        _report(pages, only=args.page)

    if args.write:
        OUT_PATH.write_text(
            json.dumps({"pages": pages, "byImage": consensus_by_image(pages)},
                       indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"\nwrote {OUT_PATH}")


if __name__ == "__main__":
    main()
