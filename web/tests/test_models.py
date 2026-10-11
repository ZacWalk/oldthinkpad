"""Consistency checks for the 3D model specs. Run from the repository root with unittest.

The specs are hand-assembled from the service references, so these tests tie
them back to their sources: every callout must match the location drawing's
legend on the machine page, every section link must exist, and placements
read from a side or rear elevation must keep the drawing's left-to-right order.
"""

import json
import math
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from tools.partsgen.specs import load
from web.main import LIBRARY_DOCS_PATH, MACHINES, MODELS_DIR, app

WEB_DIR = Path(app.root_path)
PARTS_DIR = WEB_DIR / "templates" / "parts"
MODEL_JS = WEB_DIR / "static" / "js" / "model"
EDGE_FACES = {"front", "rear", "left", "right"}
# Faces the generator places directly rather than through FACES.
SPECIAL_FACES = {"keyboard", "shelf", "hinge-bar"}
LID_FACES = {"front", "top", "back"}
PROVENANCE = {"estimated", "diagram", "drawing", "replica", "photo"}
# Assemblies the generator builds whatever the spec: the display, the case
# above the bottom cover and the bottom cover itself.
EXPLODE_ASSEMBLIES = {"lcd-assembly", "keyboard-unit", "base-cover", "bottom-cover"}
GENERIC_WORDS = {
    "and",
    "the",
    "with",
    "for",
    "see",
    "from",
    "behind",
    "front",
    "rear",
    "left",
    "right",
    "upper",
    "lower",
    "internal",
    "removable",
    "assembly",
    "assy",
    "asm",
    "unit",
    "includes",
    "include",
    "list",
    "page",
    "models",
    "model",
    "bay",
    "middle",
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in GENERIC_WORDS}


def _same_part(name: str, description: str) -> bool:
    """A spec's part name and a parts-list description share a significant word (or its plural)."""
    return any(
        a.startswith(b) or b.startswith(a)
        for a in _words(name)
        for b in _words(description)
    )


def _parts_rows(page: BeautifulSoup, drawing: str) -> dict[str, str]:
    """Parts-list rows (index to description) in the section that holds the drawing."""
    image = page.find("img", src=drawing)
    if image is None:
        return {}
    rows = {}
    for row in image.find_parent(["article", "section"]).select(
        "table.parts-table tbody tr"
    ):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cells) >= 2 and cells[0]:
            rows.setdefault(cells[0], cells[1])
    return rows


def _drawing_labels(svg: Path) -> dict[str, list[float]]:
    """The y of each catalog number printed as text in a parts drawing."""
    labels: dict[str, list[float]] = {}
    for text in (
        ElementTree.parse(svg).getroot().iter("{http://www.w3.org/2000/svg}text")
    ):
        value = re.sub(r"(?<=\d)\s+(?=\d)", "", (text.text or "").strip())
        if re.fullmatch(r"\d{1,3}[a-z]?", value):
            labels.setdefault(value, []).append(float(text.get("y")))
    return labels


def _object_keys(source: str, opening: str) -> set[str]:
    """Top-level keys of the object literal that starts at `opening`."""
    start = source.index(opening) + len(opening)
    depth, keys, token = 1, set(), ""
    for line in source[start:].splitlines():
        if depth == 1:
            match = re.match(r"\s*'?([\w-]+)'?\s*:", line)
            if match:
                keys.add(match.group(1))
        depth += line.count("{") + line.count("(") + line.count("[")
        depth -= line.count("}") + line.count(")") + line.count("]")
        if depth <= 0:
            return keys
        token = line
    raise AssertionError(f"unterminated object after {opening!r}: {token}")


def _normalise(label: str) -> str:
    label = re.sub(r"\([^)]*\)", "", label)
    return re.sub(r"\s+", " ", label).strip().lower()


def _drawing_under(target):
    """The first drawing in a section, or under a minor heading before the next heading of its rank."""
    if target.name in {"section", "article"}:
        return target.select_one("figure.hmm-figure")
    rank = int(target.name[1])
    for sibling in target.find_next_siblings():
        if re.fullmatch(r"h[1-6]", sibling.name or "") and int(sibling.name[1]) <= rank:
            return None
        found = (
            sibling
            if sibling.name == "figure" and "hmm-figure" in sibling.get("class", [])
            else sibling.select_one("figure.hmm-figure")
        )
        if found is not None:
            return found
    return None


def _legend_entries(page: BeautifulSoup, section_id: str) -> dict[int, str]:
    section = page.find(id=section_id)
    if section is None:
        return {}
    ordered = section.select_one("ol.callout-legend")
    if ordered is None:
        return {}
    entries = {}
    for item in ordered.find_all("li", recursive=False):
        number_node = item.select_one(".callout-num")
        if number_node is None:
            continue
        number_text = number_node.get_text(" ", strip=True)
        text = item.get_text(" ", strip=True)
        entries[int(number_text)] = text[len(number_text) :].strip()
    return entries


def _callout_items(spec: dict):
    """Everything in a spec that carries a callout, as (where, item)."""
    for feature in spec.get("features", []):
        yield f"feature {feature['id']}", feature
    for feature in spec.get("lid", {}).get("features", []):
        yield f"lid feature {feature['id']}", feature
    for group in spec.get("featureGroups", []):
        for feature in group.get("features", []) + group.get("lidFeatures", []):
            yield f"{'/'.join(group['variants'])}: {feature['id']}", feature
    for config in spec["configurations"]:
        for feature in config.get("features", []) + config.get("lid", {}).get(
            "features", []
        ):
            yield f"{config['id']}: {feature['id']}", feature
    trackpoint = spec.get("deck", {}).get("keyboard", {}).get("trackpoint")
    if isinstance(trackpoint, dict):
        yield "trackpoint", trackpoint
    for mechanism in spec.get("mechanisms", []):
        if isinstance(mechanism.get("risers"), dict):
            yield "keyboard risers", mechanism["risers"]


def _sections(spec: dict):
    """Every service-section link in a spec, as (where, section id)."""
    for where, item in _callout_items(spec):
        if item.get("section"):
            yield where, item["section"]
    for part in spec.get("parts", []):
        yield f"part {part['id']}", part["section"]
    deck = spec.get("deck", {})
    for key in ("keyboard", "topCover", "palmrest"):
        if deck.get(key, {}).get("section"):
            yield key, deck[key]["section"]
    if spec.get("lid", {}).get("section"):
        yield "lid", spec["lid"]["section"]
    for exterior in [
        spec.get("exterior", {}),
        *(c.get("exterior", {}) for c in spec["configurations"]),
    ]:
        if exterior.get("section"):
            yield "exterior", exterior["section"]


class ModelSpecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.paths = sorted(Path(MODELS_DIR).glob("*.json"))
        cls.specs = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in cls.paths
        }
        cls.builders = _object_keys(
            (MODEL_JS / "components.js").read_text(encoding="utf-8"),
            "const BUILDERS = {",
        )
        cls.faces = _object_keys(
            (MODEL_JS / "generator.js").read_text(encoding="utf-8"), "const FACES = {"
        )
        cls.page_sources = {
            mt: (PARTS_DIR / f"{mt}.html").read_text(encoding="utf-8")
            for mt in cls.specs
        }
        cls.pages = {
            mt: BeautifulSoup(source, "html.parser")
            for mt, source in cls.page_sources.items()
        }

    def test_specs_exist_and_are_served(self) -> None:
        self.assertLessEqual(set(self.specs), {m.mt for m in MACHINES})
        client = app.test_client()
        for mt, spec in self.specs.items():
            with self.subTest(mt=mt):
                self.assertEqual(spec["mt"], mt)
                self.assertTrue((PARTS_DIR / f"{mt}.html").is_file())
                response = client.get(f"/api/models/{mt}.json")
                self.assertEqual(response.status_code, 200)
                served = response.get_json()
                self.assertNotIn(
                    "sources", served
                )  # notes for model authors, not the viewer
                self.assertEqual(
                    served, {k: v for k, v in spec.items() if k != "sources"}
                )
                for key in ("width", "depth", "height"):
                    self.assertGreater(spec["chassis"][key], 0)

    def test_configuration_picker_covers_the_reference_tables(self) -> None:
        # Four reference-table naming conventions are not retail model identifiers.
        other_ids = {
            "N33SX(12MHZ)": "n33-12",
            "N33SX(16MHZ)": "n33-16",
            "700PS/2": "700",
            "700CPS/2": "700c",
        }
        tables = {
            machine.mt: load(machine.types or (machine.mt,)) for machine in MACHINES
        }
        for mt, spec in self.specs.items():
            with self.subTest(mt=mt):
                variants = spec["configurations"]
                ids = {v["id"] for v in variants}
                self.assertEqual(len(ids), len(variants))
                for group in spec.get("featureGroups", []):
                    self.assertTrue(
                        group["variants"] and set(group["variants"]) <= ids,
                        "A feature group must select real configurations.",
                    )
                self.assertTrue(all(v["label"].strip() for v in variants))
                expected = {
                    other_ids.get(s, s.removeprefix("IBMPS/2").lower())
                    for s in (row["designator"] for row in tables[mt])
                    if s
                }
                self.assertLessEqual(expected, ids)
                self.assertEqual(spec["page"], f"/parts/{mt}")
                if "slate" in spec:
                    self.assertFalse(
                        {"lid", "deck", "exterior", "mechanisms", "parts"} & spec.keys()
                    )
                    self.assertGreater(spec["slate"]["screen"]["diagonalIn"], 0)
                elif "unit" in spec:
                    # Luggables and docks are built from blocks, without a base and lid.
                    self.assertFalse(
                        {"lid", "deck", "exterior", "mechanisms", "parts"} & spec.keys()
                    )
                    blocks = spec["unit"]["blocks"]
                    self.assertEqual(len({b["id"] for b in blocks}), len(blocks))
                    for feature in spec.get("features", []):
                        self.assertIn(feature["block"], {b["id"] for b in blocks})
                else:
                    self.assertTrue("exterior" in spec or "deck" in spec)
                    self.assertIn("lid", spec)
        self.assertIn("370c", {v["id"] for v in self.specs["9545"]["configurations"]})

    def test_features_use_known_components_and_faces(self) -> None:
        self.assertIn("keyboard", {"keyboard"} | self.faces)
        for mt, spec in self.specs.items():
            ids = set()
            part_ids = {p["id"] for p in spec.get("parts", [])}
            features = spec.get("features", []) + spec.get("lid", {}).get(
                "features", []
            )
            for feature in features:
                with self.subTest(mt=mt, feature=feature["id"]):
                    self.assertNotIn(feature["id"], ids, "Feature ids must be unique.")
                    ids.add(feature["id"])
                    self.assertIn(feature["type"], self.builders)
                    self.assertIn(feature.get("placement", "estimated"), PROVENANCE)
                    self.assertTrue(0 <= feature["u"] <= 1 and 0 <= feature["v"] <= 1)
                    if feature in spec.get("features", []):
                        self.assertIn(feature["face"], self.faces | SPECIAL_FACES)
                        if feature["face"] in {"shelf", "hinge-bar"}:
                            self.assertIn(
                                "shelf",
                                spec.get("deck", {}).get("topCover", {}),
                                "Features mounted on a shelf need a keyboard shelf.",
                            )
                        if "part" in feature:
                            self.assertIn(
                                feature["part"],
                                part_ids,
                                "A feature can only travel with a listed part.",
                            )
                    else:
                        self.assertIn(feature.get("face", "front"), LID_FACES)
                        self.assertNotIn("part", feature)

    def test_service_sections_exist(self) -> None:
        for mt, spec in self.specs.items():
            page = self.pages[mt]
            for where, section in _sections(spec):
                with self.subTest(mt=mt, link=where):
                    self.assertIsNotNone(page.find(id=section))

    def test_legends_are_location_drawings_of_their_view(self) -> None:
        for mt, spec in self.specs.items():
            page = self.pages[mt]
            for view, section_id in spec.get("legends", {}).items():
                with self.subTest(mt=mt, view=view):
                    section = page.find(id=section_id)
                    self.assertIsNotNone(section)
                    self.assertIsNotNone(section.select_one("ol.callout-legend"))
                    self.assertTrue(_legend_entries(page, section_id))
                    self.assertIsNotNone(section.select_one("figure.hmm-figure"))
                    heading = section.find(["h2", "h3", "h4", "h5", "h6"])
                    self.assertIsNotNone(heading)
                    self.assertIn(
                        view.casefold(), heading.get_text(" ", strip=True).casefold()
                    )

    def test_exterior_sources_lead_to_the_evidence(self) -> None:
        documents = json.loads(Path(LIBRARY_DOCS_PATH).read_text(encoding="utf-8"))[
            "documents"
        ]
        page_counts = {entry["filename"]: entry["pages"] for entry in documents}
        for mt, spec in self.specs.items():
            page = self.pages[mt]
            sources = spec["sources"]
            self.assertTrue(
                {"drawing", "pdf"} & {source["kind"] for source in sources}, mt
            )
            for source in sources:
                with self.subTest(mt=mt, ref=source["ref"]):
                    self.assertTrue(source["note"].strip())
                    url = urlsplit(source["ref"])
                    kind = source["kind"]
                    if kind in {"corpus", "drawing"}:
                        self.assertEqual(url.path, spec["page"])
                        if url.fragment or kind == "drawing":
                            target = (
                                page.find(id=unquote(url.fragment))
                                if url.fragment
                                else None
                            )
                            self.assertIsNotNone(target)
                            if kind == "drawing":
                                self.assertIsNotNone(_drawing_under(target))
                    elif kind == "pdf":
                        self.assertTrue(url.path.startswith("/static/pdf/"))
                        filename = unquote(url.path.rsplit("/", 1)[1])
                        pages = page_counts[filename]
                        if url.fragment:
                            self.assertRegex(url.fragment, r"^page=[1-9]\d*$")
                            self.assertLessEqual(int(url.fragment[5:]), pages)
                    else:
                        self.assertIn(kind, {"patent", "web"})
                        self.assertEqual(url.scheme, "https")
                        self.assertTrue(url.netloc)

    def test_callouts_match_the_drawing_legends(self) -> None:
        for mt, spec in self.specs.items():
            page = self.pages[mt]
            legends = spec.get("legends", {})
            for where, item in _callout_items(spec):
                if item.get("callout") is None:
                    continue
                with self.subTest(mt=mt, item=where):
                    self.assertIn(
                        item.get("view"),
                        legends,
                        "A callout needs the view it was read from.",
                    )
                    section_id = legends[item["view"]]
                    section = page.find(id=section_id)
                    self.assertIsNotNone(section)
                    self.assertIsNotNone(section.select_one("ol.callout-legend"))
                    self.assertIsNotNone(section.select_one("figure.hmm-figure"))
                    labels = _legend_entries(page, section_id)
                    self.assertIn(item["callout"], labels)
                    legend = _normalise(labels[item["callout"]])
                    label = _normalise(item["label"])
                    self.assertTrue(
                        label.startswith(legend) or legend.startswith(label),
                        f"{item['label']!r} is callout {item['callout']} {labels[item['callout']]!r}",
                    )

    def test_docks_model_every_part_named_in_their_location_drawings(self) -> None:
        # Groups of parts rather than something visible on the outside.
        assemblies = {"main cabinet group", "tray unit"}
        for mt in ("3545", "3546"):
            labels = {_normalise(f["label"]) for f in self.specs[mt]["features"]}
            legends = self.pages[mt].find(id="locations").select("ol.callout-legend")
            for legend in legends[:2]:  # the front and rear views
                for entry in legend.find_all("li", recursive=False):
                    entry.select_one(".callout-num").extract()
                    name = _normalise(entry.get_text(" ", strip=True))
                    with self.subTest(mt=mt, part=name):
                        self.assertTrue(
                            name in assemblies
                            or any(
                                label.startswith(name) or name.startswith(label)
                                for label in labels
                            )
                        )

    def test_elevation_placements_follow_the_drawing(self) -> None:
        # Side and rear elevations number their callouts left to right as the
        # face is seen from outside, which is the spec's u direction.
        for mt, spec in self.specs.items():
            groups = {}
            for feature in spec.get("features", []):
                if (
                    feature.get("placement") == "diagram"
                    and feature["face"] in EDGE_FACES
                ):
                    groups.setdefault((feature["face"], feature["view"]), []).append(
                        feature
                    )
            for (face, view), features in groups.items():
                with self.subTest(mt=mt, face=face):
                    self.assertEqual(
                        face,
                        view,
                        "Elevation placements must come from that face's view.",
                    )
                    ordered = sorted(features, key=lambda f: f["callout"])
                    us = [f["u"] for f in ordered]
                    self.assertEqual(us, sorted(us))

    def test_parts_are_unique_and_ordered(self) -> None:
        for mt, spec in self.specs.items():
            if "exterior" in spec or "slate" in spec or "unit" in spec:
                self.assertFalse(spec.get("parts"), mt)
                self.assertNotIn("order", spec.get("lid", {}), mt)
                continue
            deck = spec.get("deck", {})
            parts = list(spec.get("parts", []))
            parts += [p for p in (deck.get("topCover"), deck.get("palmrest")) if p]
            parts.append(
                {
                    "id": deck.get("keyboard", {}).get("id", "keyboard-unit"),
                    "order": deck.get("keyboard", {}).get("order"),
                }
            )
            parts.append({"id": "lcd-assembly", "order": spec["lid"].get("order")})
            with self.subTest(mt=mt):
                ids = [p["id"] for p in parts]
                self.assertEqual(len(ids), len(set(ids)))
                orders = [p["order"] for p in parts]
                self.assertTrue(all(isinstance(o, int) for o in orders))
                self.assertEqual(
                    len(orders), len(set(orders)), "Removal order must be unambiguous."
                )
                for part in spec.get("parts", []):
                    self.assertEqual(len(part["at"]), 3)
                    self.assertTrue(all(size > 0 for size in part["size"]))

    def test_cutaways_reference_drawings_for_the_pictured_variant(self) -> None:
        for mt, spec in self.specs.items():
            variants = {c["id"] for c in spec["configurations"]}
            covered = set()
            for layout in spec.get("interiors", []):
                with self.subTest(mt=mt, drawing=layout["drawing"]):
                    selected = set(layout.get("variants", variants))
                    self.assertTrue(
                        selected
                        and selected <= variants
                        and selected.isdisjoint(covered)
                    )
                    covered.update(selected)
                    drawing = layout["drawing"]
                    self.assertTrue(
                        drawing.startswith("/static/images/parts/")
                        and drawing.endswith(".svg")
                    )
                    self.assertTrue((WEB_DIR / drawing.lstrip("/")).is_file())
                    self.assertIn(f'href="{drawing}"', self.page_sources[mt])
                    if "section" in layout:
                        self.assertIsNotNone(self.pages[mt].find(id=layout["section"]))
                    parts = layout.get("parts", spec.get("parts", []))
                    self.assertTrue(parts)
                    self.assertEqual(len({p["id"] for p in parts}), len(parts))
                    for p in layout.get("parts", []):
                        self.assertNotIn(
                            "order", p, "A catalog index is not a removal step."
                        )
                        self.assertGreater(p["index"], 0)
                        self.assertTrue(all(size > 0 for size in p["size"]))
                        for axis, span in [(0, "width"), (2, "depth")]:
                            self.assertLessEqual(
                                abs(p["at"][axis]) + p["size"][axis] / 2,
                                spec["chassis"][span] / 2,
                                p["id"],
                            )

    def test_exploded_views_follow_the_parts_list(self) -> None:
        # Every catalog number names the parts-list row it was read from, and the
        # exploded tiers keep the drawing's top-to-bottom order of those numbers.
        for mt, spec in self.specs.items():
            for layout in spec.get("interiors", []):
                parts = layout.get("parts", spec.get("parts", []))
                numbered = {
                    p["id"]: (p["index"], p["name"]) for p in parts if "index" in p
                }
                numbered.update(
                    {
                        key: (a["index"], a["name"])
                        for key, a in layout.get("assemblies", {}).items()
                        if "index" in a
                    }
                )
                blocks = spec.get("unit", {}).get("blocks", [])
                numbered.update(
                    {b["id"]: (b["index"], b["name"]) for b in blocks if "index" in b}
                )
                if not numbered:
                    continue
                with self.subTest(mt=mt, drawing=layout["drawing"]):
                    rows = _parts_rows(self.pages[mt], layout["drawing"])
                    self.assertTrue(
                        rows, "The drawing needs its parts table beside it."
                    )
                    for key, (index, name) in numbered.items():
                        self.assertIn(
                            str(index), rows, f"{key}: no parts-list row {index}"
                        )
                        self.assertTrue(
                            _same_part(name, rows[str(index)]),
                            f"{key} {name!r} is row {index} {rows[str(index)]!r}",
                        )
                    tiers = layout.get("tiers", [])
                    flat = [key for tier in tiers for key in tier]
                    self.assertEqual(
                        len(flat), len(set(flat)), "A part belongs to one tier."
                    )
                    known = (
                        {p["id"] for p in parts}
                        | set(layout.get("assemblies", {}))
                        | EXPLODE_ASSEMBLIES
                    )
                    known |= {
                        spec.get("deck", {}).get(k, {}).get("id")
                        for k in ("keyboard", "topCover", "palmrest")
                    }
                    known |= {b["id"] for b in blocks}
                    self.assertLessEqual(set(flat), known)
                    if "anchor" in layout:
                        self.assertIn(layout["anchor"], flat)
                    labels = _drawing_labels(WEB_DIR / layout["drawing"].lstrip("/"))
                    if not labels:
                        continue  # numbers drawn as outlines; the order was read by eye
                    height = float(
                        ElementTree.parse(WEB_DIR / layout["drawing"].lstrip("/"))
                        .getroot()
                        .get("viewBox")
                        .split()[3]
                    )
                    # A number may be printed twice; a tier only needs a label at or above the next one's.
                    ys = [
                        [
                            y
                            for key in tier
                            if key in numbered
                            for y in labels.get(str(numbered[key][0]), [])
                        ]
                        for tier in tiers
                    ]
                    ys = [y for y in ys if y]
                    for upper, lower in zip(ys, ys[1:]):
                        self.assertLessEqual(
                            min(upper),
                            max(lower) + height * 0.06,
                            f"tiers out of drawing order: {tiers}",
                        )

    def test_keyboard_rows_fill_the_key_field(self) -> None:
        # Gaps are negative widths, so every row, gaps included, must span the
        # same number of keys or its right-hand end comes adrift.
        for mt, spec in self.specs.items():
            keyboard = spec.get("deck", {}).get("keyboard", {})
            if "rows" not in keyboard:
                continue
            with self.subTest(mt=mt):
                units = keyboard["units"]
                for index, row in enumerate(keyboard["rows"]):
                    self.assertAlmostEqual(
                        sum(abs(w) for w in row["widths"]),
                        units,
                        places=6,
                        msg=f"row {index}",
                    )
                    self.assertTrue(
                        any(w > 0 for w in row["widths"]), f"row {index} has no keys"
                    )
                    self.assertEqual(
                        len(row["legends"].split()),
                        sum(w > 0 for w in row["widths"]),
                        "Gaps must not consume a printed key legend.",
                    )
                trackpoint = keyboard.get("trackpoint", {})
                if "row" in trackpoint:
                    self.assertTrue(0 < trackpoint["row"] < len(keyboard["rows"]))
                if "x" in trackpoint:
                    self.assertTrue(0 < trackpoint["x"] < units)

    def test_lids_close_at_the_published_height(self) -> None:
        for mt, spec in self.specs.items():
            if "slate" in spec or "unit" in spec:
                continue
            lid = spec["lid"]
            published = spec.get("calibration", {}).get("published", {})
            with self.subTest(mt=mt):
                if "heightClosed" in published:
                    self.assertAlmostEqual(
                        spec["chassis"]["height"] + lid["thickness"],
                        published["heightClosed"],
                        delta=0.5,
                    )
                self.assertLessEqual(
                    lid.get("defaultAngle", 105), lid.get("maxAngle", 140)
                )
                self.assertLessEqual(lid.get("maxAngle", 140), 180)
                if "hinge" in lid:
                    self.assertTrue(
                        0 < lid["hinge"]["inset"] < spec["chassis"]["depth"] / 4
                    )
                if "skirt" in lid:
                    self.assertLess(lid["skirt"]["depth"], lid["thickness"])
                for span in lid.get("knuckles", {}).get("spans", []):
                    start, end = span[:2]
                    self.assertTrue(0 <= start < end <= lid["width"])
                    self.assertIn(
                        len(span), (2, 3), "A span is [from, to] or [from, to, radius]."
                    )

    def _split_butterflies(self):
        for mt, spec in self.specs.items():
            for mechanism in spec.get("mechanisms", []):
                if mechanism["type"] == "butterfly" and "split" in mechanism:
                    yield mt, spec["deck"]["keyboard"], mechanism

    def test_butterfly_split_runs_between_keys(self) -> None:
        for mt, keyboard, butterfly in self._split_butterflies():
            with self.subTest(mt=mt):
                rows, split = keyboard["rows"], butterfly["split"]
                self.assertEqual(len(split), len(rows), "One split point per row.")
                self.assertEqual(
                    split, sorted(split), "The seam must step one way across the rows."
                )
                border = []
                for index, (row, seam) in enumerate(zip(rows, split)):
                    for start, end in _keys(row):
                        self.assertFalse(
                            start + 1e-6 < seam < end - 1e-6,
                            f"row {index}: the split cuts a key",
                        )
                    left = [
                        label
                        for (_, end), label in zip(_keys(row), row["legends"].split())
                        if end <= seam + 1e-6
                    ]
                    border.append(left[-1] if left else None)
                # Left-pallet border, IBM US5543787A fig. 2C; arrows stay on the right.
                self.assertEqual(border, ["Esc", "F4", "4", "T", "H", "M", "Alt", None])

    def test_butterfly_halves_interleave_when_stowed(self) -> None:
        # Stowed, each half has moved stowOffset inward and only the right
        # half has moved rearward (stowSlide). Wherever a row of one
        # half then shares a depth with a row of the other, the left half's
        # plate must stop short of the right's.
        for mt, keyboard, butterfly in self._split_butterflies():
            with self.subTest(mt=mt):
                key = keyboard["width"] / keyboard["units"]
                bands = _row_bands(keyboard)
                left, right = _plate_edges(keyboard, butterfly["split"])
                shift = butterfly["stowSlide"] / key
                travel = 2 * butterfly["stowOffset"] / key
                for i, (l0, l1) in enumerate(bands):
                    for j, (r0, r1) in enumerate(bands):
                        if l0 + shift < r1 and r0 < l1 + shift:
                            self.assertLessEqual(
                                left[i] + travel,
                                right[j],
                                f"stowed left row {i} overlaps right row {j}",
                            )

    def test_stowed_butterfly_fits_inside_the_closed_lid(self) -> None:
        # The stowed halves must clear the closed lid's skirt, the shelf's rail
        # and the lid's knuckles, which turn about the hinge axis. z runs
        # forward from the chassis centre, as in the generator.
        for mt, keyboard, butterfly in self._split_butterflies():
            spec = self.specs[mt]
            chassis, lid, deck = spec["chassis"], spec["lid"], spec["deck"]
            with self.subTest(mt=mt):
                key = keyboard["width"] / keyboard["units"]
                inward, wall = butterfly["stowOffset"], lid["skirt"]["wall"]
                plate_half = keyboard["width"] / 2 + PLATE_MARGIN
                self.assertLessEqual(plate_half - inward, lid["width"] / 2 - wall)

                bands = _row_bands(keyboard)
                front = (
                    chassis["depth"] / 2
                    - deck.get("palmrestDepth", 60)
                    - deck.get("keyboardGap", 4)
                    + PLATE_MARGIN
                )
                rear = front - (bands[-1][1] - bands[0][0]) * key
                self.assertLessEqual(front, chassis["depth"] / 2 - wall)
                stowed_rear = rear - butterfly["stowSlide"]
                rail = deck.get("topCover", {}).get("shelf", {}).get("rail")
                if rail:
                    self.assertGreaterEqual(
                        stowed_rear, -chassis["depth"] / 2 + rail["depth"]
                    )

                # The right half's rear row runs from its plate edge to the
                # plate's right end; a knuckle above it must clear its rear.
                _, right = _plate_edges(keyboard, butterfly["split"])
                row_from = right[0] * key - keyboard["width"] / 2 - inward
                axis = -chassis["depth"] / 2 + lid["hinge"]["inset"]
                rise = max(0.0, -deck.get("keyboardDrop", 6) - lid["hinge"]["height"])
                for span in lid.get("knuckles", {}).get("spans", []):
                    radius = span[2] if len(span) > 2 else lid["knuckles"]["radius"]
                    x0, x1 = span[0] - lid["width"] / 2, span[1] - lid["width"] / 2
                    if x1 <= row_from or x0 >= plate_half - inward or rise >= radius:
                        continue
                    reach = (radius**2 - rise**2) ** 0.5
                    self.assertGreaterEqual(
                        stowed_rear,
                        axis + reach,
                        f"the knuckle at {span[:2]} meets the stowed keyboard",
                    )

    def test_keyboard_shelf_clears_the_keys_and_the_lid(self) -> None:
        # Heights are in mm above the base's underside. A raised panel must
        # clear the key tops under it and the closed lid's bezel over it, and
        # the rail must stay within what the turning lid keeps clear of round
        # the hinge axis: the distance to its face, or its recess.
        for mt, spec in self.specs.items():
            shelf = spec.get("deck", {}).get("topCover", {}).get("shelf")
            if not shelf:
                continue
            chassis, lid, deck = spec["chassis"], spec["lid"], spec["deck"]
            hinge, rail = lid["hinge"], shelf["rail"]
            with self.subTest(mt=mt):
                base = chassis["height"]
                bezel = base + lid["skirt"]["depth"]
                key_top = (
                    base
                    - deck.get("keyboardDrop", 6)
                    + deck["keyboard"].get("plateThickness", 2.4)
                    + KEY_HEIGHT
                )
                panel_top = base + shelf.get("thickness", 1.5)
                if "overKeys" in shelf:
                    self.assertGreaterEqual(shelf["overKeys"], 0.3)
                    panel_top = (
                        key_top + shelf["overKeys"] + shelf.get("thickness", 1.5)
                    )
                    # The raised panel starts at the rail's front, ahead of the axis.
                    self.assertGreater(rail["depth"], hinge["inset"])
                self.assertLessEqual(
                    max(key_top, panel_top),
                    bezel - 1,
                    "the closed lid meets the keyboard or shelf",
                )

                limit = hinge.get("recess", lid["skirt"]["depth"] - hinge["height"])
                self.assertLessEqual(
                    _rail_reach(rail, hinge),
                    limit - 0.5,
                    "the turning lid meets the rail",
                )
                if "recess" in hinge:
                    # The recess must leave some of the lid's back, and reach
                    # past the chamfer under it, which buildLid makes 0.55 of
                    # the lid's depth behind the bezel.
                    self.assertLessEqual(
                        hinge["recess"], lid["thickness"] - hinge["height"] - 2
                    )
                    chamfer = (
                        lid["thickness"]
                        - hinge["height"]
                        - (lid["thickness"] - lid["skirt"]["depth"]) * 0.55
                    )
                    self.assertGreaterEqual(
                        hinge["recess"], math.hypot(chamfer, hinge["inset"])
                    )

                # Features on the rail sit on its face above the panel.
                face = base + rail["height"] - rail.get("radius", 3) - panel_top
                for feature in spec.get("features", []):
                    if feature.get("face") == "hinge-bar":
                        self.assertLessEqual(
                            feature["options"]["height"], face, feature["id"]
                        )


# How far the generator's key plate reaches past the key field, and how far
# its key caps stand above the plate, in mm.
PLATE_MARGIN = 2
KEY_HEIGHT = 3.2


def _rail_reach(rail: dict, hinge: dict) -> float:
    """The farthest a shelf's rail reaches from the lid's hinge axis, in mm.

    The rail stands on the base from its rear edge; relative to the axis, z
    runs forward and y up. Each rounded top corner is bounded by its arc's
    centre distance plus its radius.
    """
    rear, front = -hinge["inset"], rail["depth"] - hinge["inset"]
    bottom, top = -hinge["height"], rail["height"] - hinge["height"]
    reach = max(math.hypot(rear, bottom), math.hypot(front, bottom))
    for z, radius, inward in (
        (front, rail.get("radius", 3), -1),
        (rear, rail.get("rearRadius", 0), 1),
    ):
        reach = max(reach, math.hypot(z + inward * radius, top - radius) + radius)
    return reach


def _keys(row: dict):
    """(start, end) of each key in a row, in keys from the left edge."""
    x = 0.0
    for width in row["widths"]:
        if width > 0:
            yield x, x + width
        x += abs(width)


def _row_bands(keyboard: dict) -> list[list[float]]:
    """Each row's depth on the plate, in keys back from the first row's rear edge."""
    key = keyboard["width"] / keyboard["units"]
    starts = [0.0]
    for row in keyboard["rows"]:
        starts.append(starts[-1] + row.get("pitch", 1))
    bands = [[a, b] for a, b in zip(starts, starts[1:])]
    bands[0][0] -= (keyboard.get("rearStrip", 0) + PLATE_MARGIN) / key
    bands[-1][1] += (keyboard.get("frontLip", 0) + PLATE_MARGIN) / key
    return bands


def _plate_edges(keyboard: dict, split: list[float]) -> tuple[list[float], list[float]]:
    """Per row, where the left half's plate ends and the right half's begins, in keys.

    The plates meet at the split, except in the rear row, where each reaches
    only a plate margin past its own keys.
    """
    margin = PLATE_MARGIN * keyboard["units"] / keyboard["width"]
    left, right = list(split), list(split)
    rear = list(_keys(keyboard["rows"][0]))
    lefts = [end for start, end in rear if (start + end) / 2 < split[0]]
    rights = [start for start, end in rear if (start + end) / 2 >= split[0]]
    left[0] = max(lefts) + margin if lefts else float("-inf")
    right[0] = min(rights) - margin if rights else float("inf")
    return left, right


if __name__ == "__main__":
    unittest.main()
