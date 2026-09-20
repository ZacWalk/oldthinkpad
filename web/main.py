"""
OldThinkPad - Flask application.

A field guide to early IBM portables and ThinkPads (1989-1999): pre-rendered
service-reference pages, a library of the original PDFs and an experimental
3D workbench. https://oldthinkpad.com
"""

import base64
from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
import re
import threading
from urllib.parse import quote, urlsplit
from xml.sax.saxutils import escape as xml_escape

from flask import (
    Flask,
    Response,
    abort,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

if __package__:
    from . import post_codes
else:  # App Engine loads web/main.py as the top-level module "main".
    import post_codes

app = Flask(__name__)

SITE_URL = os.environ.get("SITE_URL", "https://oldthinkpad.com").rstrip("/")
REPORT_URL = "https://github.com/ZacWalk/oldthinkpad/issues"
REPOSITORY_URL = "https://github.com/ZacWalk/oldthinkpad"
# Structured data credits the site's author by the Person @id zacwalk.com defines,
# which ties all of Zac Walker's sites together for search engines.
SITE_AUTHOR = {
    "@type": "Person",
    "@id": "https://zacwalk.com/#zac",
    "name": "Zac Walker",
    "url": "https://zacwalk.com/",
}

_IS_PROD = os.getenv("GAE_ENV", "").startswith("standard")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
MODELS_DIR = os.path.join(DATA_DIR, "models")
STATIC_DIR = os.path.join(BASE_DIR, "static")
PDF_DIR = os.path.join(STATIC_DIR, "pdf")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
PARTS_TEMPLATES_DIR = os.path.join(TEMPLATES_DIR, "parts")
LIBRARY_DOCS_PATH = os.path.join(DATA_DIR, "library_documents.json")
FRU_INDEX_PATH = os.path.join(DATA_DIR, "fru_index.csv")
POST_INDEX_PATH = os.path.join(DATA_DIR, "post_codes.csv")


# ---------------------------------------------------------------------------
# Machine catalogue
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Machine:
    """One machine reference page (web/templates/parts/<mt>.html)."""

    mt: str  # route code: /parts/<mt>
    name: str  # canonical name; must match the reference page's <h1>
    family: str  # key into MACHINE_FAMILIES
    years: str  # announcement years (from IBM's PSREF where it lists them); en dash for a range
    blurb: str
    types: tuple = ()  # every machine type the page covers, when there is more than one
    keywords: str = ""  # further model names for the catalogue filter

    @property
    def type_label(self) -> str:
        return " / ".join(self.types or (self.mt,))

    @property
    def url(self) -> str:
        return f"/parts/{self.mt}"

    @property
    def display_blurb(self) -> str:
        return keep_units_together(self.blurb)


MACHINE_FAMILIES = (
    # (section id, heading, label for the jump links)
    ("ibm-portables", "Pre-ThinkPad IBM Portables", "Pre-ThinkPad portables"),
    ("thinkpad-laptops", "ThinkPad Laptops", "ThinkPad laptops"),
    ("pen-tablets", "ThinkPad Pen Tablets", "Pen tablets"),
    ("docks", "Docks and Expansion Units", "Docks and expansion units"),
)

MACHINES = (
    Machine(
        "8573",
        "IBM PS/2 P70 386 and P75 486",
        "ibm-portables",
        "1989–90",
        "Micro Channel portables: the P70 with a 20 MHz 386 and VGA, and the P75 with a "
        "33 MHz 486 and XGA graphics.",
        keywords="P70 P75 386 486 Micro Channel",
    ),
    Machine(
        "8543",
        "IBM PS/2 L40 SX",
        "ibm-portables",
        "1991",
        "IBM’s first PS/2 laptop: a 20 MHz 386SX with a 10-inch monochrome VGA "
        "screen, weighing under 8 lb.",
        keywords="L40SX Laptop 40 SX",
    ),
    Machine(
        "8554",
        "IBM PS/2 CL57 SX",
        "ibm-portables",
        "1991",
        "A 20 MHz 386SX laptop with a 10.4-inch active-matrix colour screen and a "
        "built-in trackball.",
        keywords="CL57SX color TFT",
    ),
    Machine(
        "8551",
        "IBM PS/2 Note N51 SX / SLC and N33 SX",
        "ibm-portables",
        "1991–92",
        "Slim PS/2 notebooks with 9.5-inch monochrome screens: the 386SX-based "
        "N33 SX and the N51 SX and N51 SLC.",
        types=("8533", "8551"),
        keywords="N33SX N51SX N51SLC PS/55 Note",
    ),
    Machine(
        "2614",
        "IBM PS/note N45 SL",
        "ibm-portables",
        "1992",
        "A 25 MHz 386SL notebook on the AT bus, with VGA, a 3.5-inch diskette drive and a "
        "120 MB hard disk.",
        keywords="N45SL PS/note",
    ),
    Machine(
        "9552",
        "ThinkPad 700 / 720",
        "thinkpad-laptops",
        "1992–93",
        "The first ThinkPads: the 700 and 700C with a 25 MHz 486SLC, followed by the "
        "50 MHz 720 and 720C.",
        keywords="700C 720C PS/2",
    ),
    Machine(
        "2615",
        "ThinkPad 300",
        "thinkpad-laptops",
        "1992",
        "A 25 MHz 386SL notebook with a 9.5-inch monochrome screen and Ethernet "
        "built into the system board.",
    ),
    Machine(
        "2603",
        "ThinkPad 500",
        "thinkpad-laptops",
        "1993",
        "A subnotebook under 4 lb with a 50 MHz 486SLC2 and a 7.4-inch monochrome "
        "screen.",
    ),
    Machine(
        "2618",
        "ThinkPad 350 and PS/note 425",
        "thinkpad-laptops",
        "1993",
        "A 25 MHz 486SL notebook with a built-in diskette drive and a PCMCIA slot; the 350C "
        "has a colour screen.",
        keywords="350 350C PS/note 425",
    ),
    Machine(
        "9545",
        "ThinkPad 750 / 755 and 370C",
        "thinkpad-laptops",
        "1993–95",
        "IBM’s premium 486 and Pentium notebooks, from the 750 to the CD-ROM 755CD "
        "and Pentium 755CX, plus the 370C.",
        keywords="750C 750Cs 750P 750CE 755C 755Cs 755CE 755CSE 755CD 755CX 755CV "
        "755CDV 370C",
    ),
    Machine(
        "2604",
        "ThinkPad 510Cs",
        "thinkpad-laptops",
        "1994",
        "The colour successor to the ThinkPad 500: a 50 MHz 486BL2 with a 7.7-inch "
        "dual-scan screen.",
        keywords="510 Blue Lightning",
    ),
    Machine(
        "2619",
        "ThinkPad 355",
        "thinkpad-laptops",
        "1994",
        "A 33 MHz 486SX notebook sold through retailers, with a monochrome, dual-scan "
        "or 8.4-inch TFT colour screen.",
        keywords="355C 355Cs",
    ),
    Machine(
        "2620",
        "ThinkPad 360",
        "thinkpad-laptops",
        "1994–95",
        "486SX and 486DX2 notebooks with monochrome or colour screens, plus the "
        "pen-enabled 360P and 360PE.",
        keywords="360C 360Cs 360CE 360CSE 360P 360PE",
    ),
    Machine(
        "2610",
        "ThinkPad 340 / 345",
        "thinkpad-laptops",
        "1994–95",
        "Budget notebooks: the 486SLC2 340 and 340CSE, and the 486DX4 345C and "
        "345CS sold outside the US.",
        keywords="340CSE 345C 345CS",
    ),
    Machine(
        "2630",
        "ThinkPad 701 “Butterfly”",
        "thinkpad-laptops",
        "1995",
        "The 701C and 701CS: a 10.4-inch 486 subnotebook whose TrackWrite keyboard "
        "expands to full size as the lid opens.",
        keywords="701C 701CS Butterfly TrackWrite",
    ),
    Machine(
        "2625",
        "ThinkPad 365",
        "thinkpad-laptops",
        "1995–97",
        "IBM’s value line, from the 486 365C and 365CS to the Pentium 365X; D models "
        "add a CD-ROM drive.",
        keywords="365C 365CD 365CS 365CSD 365E 365ED 365X 365XD",
    ),
    Machine(
        "9546",
        "ThinkPad 760 / 765",
        "thinkpad-laptops",
        "1995–97",
        "High-end Pentium notebooks with screens up to 13.3 inches and an automatic "
        "tilt-up keyboard.",
        types=("9546", "9547"),
        keywords="760C 760CD 760E 760ED 760EL 760ELD 760L 760LD 760XL 760XD 765D 765L",
    ),
    Machine(
        "2640",
        "ThinkPad 560",
        "thinkpad-laptops",
        "1996–98",
        "A slim Pentium notebook, 1.2 inches thick and about 4 lb, with an external "
        "diskette drive: the 560, 560E, 560X and 560Z.",
        keywords="560E 560X 560Z",
    ),
    Machine(
        "2635",
        "ThinkPad 380 / 385",
        "thinkpad-laptops",
        "1997–98",
        "Pentium notebooks with a built-in diskette drive and, on most models, a "
        "CD-ROM, up to the Pentium II 380Z.",
        keywords="380D 380E 380ED 380XD 380Z 385D 385CD 385ED 385XD",
    ),
    Machine(
        "9548",
        "ThinkPad 770",
        "thinkpad-laptops",
        "1997–99",
        "IBM’s high-end multimedia notebook: Pentium MMX to Pentium II, 13.3- to "
        "14.1-inch screens up to 1280 × 1024, and CD-ROM or DVD-ROM drives.",
        types=("9548", "9549"),
        keywords="770E 770ED 770X 770Z",
    ),
    Machine(
        "2626",
        "ThinkPad 390 / 390E",
        "thinkpad-laptops",
        "1998–99",
        "Mainstream Pentium MMX and Pentium II notebooks with 12.1- to 14.1-inch "
        "screens and a built-in diskette drive and CD-ROM.",
        keywords="390E 390X i Series 1700",
    ),
    Machine(
        "2609",
        "ThinkPad 240",
        "thinkpad-laptops",
        "1999",
        "A 10.4-inch Celeron subnotebook weighing just under 3 lb, with a 95%-size "
        "keyboard.",
        keywords="240X 240Z",
    ),
    Machine(
        "2523",
        "ThinkPad 710T",
        "pen-tablets",
        "1993",
        "A slate pen tablet: a 25 MHz 486SLC, a 9.5-inch transflective monochrome "
        "screen and hard-disk or solid-state storage.",
        keywords="710",
    ),
    Machine(
        "2524",
        "ThinkPad 730T / 730TE",
        "pen-tablets",
        "1994–95",
        "Pen tablets for mobile field workers: the 33 MHz 486SX 730T and the faster "
        "486DX4 730TE.",
        keywords="730",
    ),
    Machine(
        "3550",
        "ThinkPad Expansion Unit",
        "docks",
        "",
        "IBM’s expansion unit, models 001 and 002, with its own checkout procedures, locations "
        "and parts list.",
        keywords="Expansion Unit 3550",
    ),
    Machine(
        "3545",
        "ThinkPad Dock I",
        "docks",
        "",
        "A docking station with a full-size AT slot, SCSI storage, stereo speakers and a "
        "70-watt power supply.",
        keywords="Dock I 3545 docking station",
    ),
    Machine(
        "3546",
        "ThinkPad Dock II",
        "docks",
        "",
        "A docking station for the ThinkPad 360, 750 and 755, with two AT slots, two PC Card "
        "slots and room for two SCSI devices.",
        keywords="Dock II 3546 docking station",
    ),
)
MACHINES_BY_MT = {machine.mt: machine for machine in MACHINES}
_LOOKUP_MACHINE_NAMES = {
    **{machine.mt: machine.name for machine in MACHINES},
    "8551": "IBM PS/2 Note N51 SX / N51 SLC",
}


def machine_families():
    """MACHINE_FAMILIES with their machines, in catalogue order."""
    return [
        {
            "id": family_id,
            "title": title,
            "label": label,
            "machines": [m for m in MACHINES if m.family == family_id],
        }
        for family_id, title, label in MACHINE_FAMILIES
    ]


# ---------------------------------------------------------------------------
# Document library
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LibraryCategory:
    key: str  # "category" in library_documents.json
    id: str
    title: str
    intro: str


# The library groups documents under these keys, so keep the "category"
# values in library_documents.json in step with them.
LIBRARY_CATEGORIES = (
    LibraryCategory(
        "Hardware Maintenance Manuals",
        "maintenance-manuals",
        "Hardware maintenance manuals",
        "IBM’s hardware maintenance manuals (HMMs): checkout and diagnostic procedures, "
        "symptom-to-FRU (field-replaceable unit) indexes, removal steps and parts lists. "
        "The machine references are generated from these.",
    ),
    LibraryCategory(
        "PSREF / Withdrawal Books",
        "specifications",
        "Specifications (PSREF)",
        "Personal Systems Reference (PSREF) books: model-by-model specifications, "
        "prices, and announcement and withdrawal dates.",
    ),
    LibraryCategory(
        "Reference",
        "reference",
        "Reference and user guides",
        "A model-to-manual cross-reference and an owner’s guide.",
    ),
    LibraryCategory(
        "Marketing Materials",
        "brochures",
        "ThinkPad brochures and advertisements",
        "How IBM presented these machines at the time: brochures, specification sheets "
        "and print advertisements.",
    ),
    LibraryCategory(
        "Earlier IBM Portables",
        "earlier-portables",
        "Earlier IBM portables",
        "Brochures for the portables that came before the ThinkPad, from the 1984 "
        "Portable PC to the PS/2 laptops.",
    ),
    LibraryCategory(
        "IBM History",
        "ibm-history",
        "IBM history",
        "Background on IBM itself: company chronologies, the 1987 PS/2 launch and older "
        "publications.",
    ),
)
OTHER_CATEGORY = LibraryCategory(
    "Other Documents",
    "other-documents",
    "Other documents",
    "Files that have not been catalogued yet.",
)
_CATEGORIES_BY_KEY = {category.key: category for category in LIBRARY_CATEGORIES}


_LIBRARY_CACHE: dict[tuple[str, str], tuple[tuple, tuple[dict, ...]]] = {}
_LIBRARY_CACHE_LOCK = threading.Lock()


def _stat_stamp(path) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def _read_library_metadata() -> list:
    """Curated entries from library_documents.json."""
    try:
        with open(LIBRARY_DOCS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [entry for entry in data.get("documents", []) if entry.get("filename")]


def _pdf_url(filename: str) -> str:
    return f"/static/pdf/{quote(filename)}"


def _pdf_size(filename: str):
    try:
        return os.path.getsize(os.path.join(PDF_DIR, filename))
    except OSError:
        return None


def load_library_documents():
    """Every PDF under static/pdf/, merged with its curated metadata.

    Documents keep the order of library_documents.json; files without an entry
    follow in filename order. An entry with ``alias_of`` is a byte-identical copy,
    offered as an alternative download of that document rather than listed twice.
    Cached by (library_documents.json, static/pdf/) stat stamp so edits show live
    in local dev without re-scanning disk on every request.
    """
    cache_key = (LIBRARY_DOCS_PATH, PDF_DIR)
    if _IS_PROD:
        with _LIBRARY_CACHE_LOCK:
            cached = _LIBRARY_CACHE.get(cache_key)
            if cached is not None:
                return list(cached[1])
    stamp = (_stat_stamp(LIBRARY_DOCS_PATH), _stat_stamp(PDF_DIR))
    with _LIBRARY_CACHE_LOCK:
        cached = _LIBRARY_CACHE.get(cache_key)
        if cached is not None and cached[0] == stamp:
            return list(cached[1])

    files = []
    if os.path.isdir(PDF_DIR):
        files = sorted(f for f in os.listdir(PDF_DIR) if f.lower().endswith(".pdf"))
    present = set(files)
    meta = {}
    for entry in _read_library_metadata():
        if entry["filename"] in present:
            meta.setdefault(entry["filename"], entry)
    order = list(meta) + [f for f in files if f not in meta]

    def alias_target(filename):
        # Only a present, non-alias target can absorb a copy; anything else is
        # listed on its own so that no file drops out of the library.
        target = meta.get(filename, {}).get("alias_of")
        if (
            target in present
            and target != filename
            and not meta.get(target, {}).get("alias_of")
        ):
            return target
        return None

    documents, by_name = [], {}
    for filename in order:
        if alias_target(filename):
            continue
        entry = meta.get(filename, {})
        category = entry.get("category")
        doc = {
            "filename": filename,
            "title": entry.get("title") or re.sub(r"[_-]+", " ", filename[:-4]),
            "description": keep_units_together(entry.get("description", "")),
            "category": (
                category if category in _CATEGORIES_BY_KEY else OTHER_CATEGORY.key
            ),
            "pages": entry.get("pages"),
            "size": format_file_size(_pdf_size(filename)),
            "url": _pdf_url(filename),
            "machines": [
                MACHINES_BY_MT[mt]
                for mt in entry.get("machines", [])
                if mt in MACHINES_BY_MT
            ],
            "aliases": [],
        }
        documents.append(doc)
        by_name[filename] = doc
    for filename in order:
        target = alias_target(filename)
        if target in by_name:
            by_name[target]["aliases"].append(
                {"filename": filename, "url": _pdf_url(filename)}
            )
    frozen = tuple(documents)
    with _LIBRARY_CACHE_LOCK:
        _LIBRARY_CACHE[cache_key] = (stamp, frozen)
    return list(frozen)


def group_library_documents(documents):
    """[(LibraryCategory, [document, ...]), ...] in display order, skipping empty ones."""
    grouped = {}
    for doc in documents:
        grouped.setdefault(doc["category"], []).append(doc)
    return [
        (category, grouped[category.key])
        for category in (*LIBRARY_CATEGORIES, OTHER_CATEGORY)
        if category.key in grouped
    ]


def keep_units_together(text: str) -> str:
    """Stop a line breaking between a number and its unit ("20 MHz", "8 lb")."""
    return re.sub(r"(\d) (MHz|GHz|KB|MB|GB|lb|kg|mm|inches)\b", "\\1\u00a0\\2", text)


def format_file_size(size) -> str:
    if not size:
        return ""
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))}\u00a0KB"
    return f"{size / (1024 * 1024):.1f}\u00a0MB"


# ---------------------------------------------------------------------------
# 3D model specs
# ---------------------------------------------------------------------------
_MODEL_SPEC_CACHE: dict[str, tuple[tuple[int, int] | None, dict | None, str | None]] = (
    {}
)
_MODEL_SPEC_CACHE_LOCK = threading.Lock()
_MODEL_LIST_CACHE: dict[str, tuple[tuple, tuple[dict, ...]]] = {}
_MODEL_LIST_CACHE_LOCK = threading.Lock()


def _load_model_entry(code: str) -> tuple[dict | None, str | None]:
    """Return (spec_dict, public_json) for one machine, cached by (mtime_ns, size)."""
    if not re.fullmatch(r"[0-9]{4}", code):
        return None, None
    path = os.path.join(MODELS_DIR, f"{code}.json")
    if _IS_PROD:
        with _MODEL_SPEC_CACHE_LOCK:
            cached = _MODEL_SPEC_CACHE.get(path)
            if cached is not None:
                return cached[1], cached[2]
    stamp = _stat_stamp(path)
    if stamp is None:
        if _IS_PROD:
            with _MODEL_SPEC_CACHE_LOCK:
                _MODEL_SPEC_CACHE[path] = (None, None, None)
        return None, None
    with _MODEL_SPEC_CACHE_LOCK:
        cached = _MODEL_SPEC_CACHE.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
    try:
        with open(path, "r", encoding="utf-8") as f:
            spec = json.load(f)
    except (OSError, ValueError):
        return None, None
    public = {key: value for key, value in spec.items() if key != "sources"}
    public_json = json.dumps(public)
    with _MODEL_SPEC_CACHE_LOCK:
        _MODEL_SPEC_CACHE[path] = (stamp, spec, public_json)
    return spec, public_json


def load_model_spec(code: str):
    """Return one machine's 3D model spec, or None."""
    return _load_model_entry(code)[0]


def list_model_specs():
    """Available workbench entries in catalogue order, with the pictured configuration."""
    if _IS_PROD:
        with _MODEL_LIST_CACHE_LOCK:
            cached = _MODEL_LIST_CACHE.get(MODELS_DIR)
            if cached is not None:
                return list(cached[1])
    loaded = [(machine, load_model_spec(machine.mt)) for machine in MACHINES]
    stamp = tuple(id(spec) for _, spec in loaded)
    with _MODEL_LIST_CACHE_LOCK:
        cached = _MODEL_LIST_CACHE.get(MODELS_DIR)
        if cached is not None and cached[0] == stamp:
            return list(cached[1])
    specs = tuple(
        {
            "mt": machine.mt,
            "name": machine.name,
            "type_label": machine.type_label,
            "url": machine.url,
            "pictured": spec["configurations"][0]["label"],
        }
        for machine, spec in loaded
        if spec
    )
    with _MODEL_LIST_CACHE_LOCK:
        _MODEL_LIST_CACHE[MODELS_DIR] = (stamp, specs)
    return list(specs)


# ---------------------------------------------------------------------------
# Static asset versioning
# ---------------------------------------------------------------------------
_ASSET_HASH_CACHE: dict[str, tuple[tuple[int, int], str]] = {}
_ASSET_HASH_LOCK = threading.Lock()


def asset_url(filename: str) -> str:
    """Return /static/<filename>?v=<short-sha256> so 30d caching stays fresh after deploys."""
    if _IS_PROD:
        with _ASSET_HASH_LOCK:
            cached = _ASSET_HASH_CACHE.get(filename)
            if cached is not None:
                return url_for("static", filename=filename, v=cached[1])
    path = os.path.join(STATIC_DIR, *filename.split("/"))
    stamp = _stat_stamp(path)
    if stamp is None:
        return url_for("static", filename=filename)
    with _ASSET_HASH_LOCK:
        cached = _ASSET_HASH_CACHE.get(filename)
        if cached is not None and cached[0] == stamp:
            return url_for("static", filename=filename, v=cached[1])
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    version = digest.hexdigest()[:10]
    with _ASSET_HASH_LOCK:
        _ASSET_HASH_CACHE[filename] = (stamp, version)
    return url_for("static", filename=filename, v=version)


# ---------------------------------------------------------------------------
# Request hooks
# ---------------------------------------------------------------------------
@app.context_processor
def inject_site_context():
    return {
        "current_year": date.today().year,
        "site_url": SITE_URL,
        "site_author": SITE_AUTHOR,
        "report_url": REPORT_URL,
        "repository_url": REPOSITORY_URL,
        "asset_url": asset_url,
    }


_CANONICAL_HOST = urlsplit(SITE_URL).hostname
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0"}

# Keep in sync with the Three.js <script type="importmap"> in base.html and models.html.
_IMPORTMAP_JSON = '{"imports":{"three":"/static/js/vendor/three.module.js"}}'
_IMPORTMAP_SHA256 = base64.b64encode(
    hashlib.sha256(_IMPORTMAP_JSON.encode("utf-8")).digest()
).decode("ascii")
_CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        f"script-src 'self' 'sha256-{_IMPORTMAP_SHA256}'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'self'",
    )
)


@dataclass(frozen=True)
class _FruIndex:
    entries: tuple[tuple[str, str, dict[str, str]], ...]
    by_number: dict[str, list[dict[str, str]]]
    all_items: tuple[tuple[str, list[dict[str, str]]], ...]


@dataclass(frozen=True)
class _PostIndex:
    rows: tuple[dict[str, str], ...]
    by_mt: dict[str, tuple[dict[str, str], ...]]
    all_groups: tuple[tuple[str, list[dict[str, str]]], ...]
    uncovered: tuple[str, ...]


_CSV_CACHE: dict[str, tuple[tuple[int, int], tuple[dict[str, str], ...]]] = {}
_FRU_INDEX_CACHE: dict[str, tuple[tuple[dict[str, str], ...], _FruIndex]] = {}
_POST_INDEX_CACHE: dict[str, tuple[tuple[dict[str, str], ...], _PostIndex]] = {}
_CSV_CACHE_LOCK = threading.Lock()


def _load_csv_rows(path) -> tuple[dict[str, str], ...]:
    """Return parsed CSV rows for `path`, cached by (path, mtime_ns, size)."""
    key = os.fspath(path)
    stat = os.stat(key)
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _CSV_CACHE_LOCK:
        cached = _CSV_CACHE.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]
    with open(key, encoding="utf-8", newline="") as stream:
        rows = tuple(csv.DictReader(stream))
    with _CSV_CACHE_LOCK:
        _CSV_CACHE[key] = (stamp, rows)
    return rows


def _load_fru_index(path) -> _FruIndex:
    """Return pre-indexed FRU lookup structures tied to `_load_csv_rows(path)`."""
    key = os.fspath(path)
    rows = _load_csv_rows(key)
    with _CSV_CACHE_LOCK:
        cached = _FRU_INDEX_CACHE.get(key)
        if cached is not None and cached[0] is rows:
            return cached[1]
    entries = []
    by_number: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        machine = _LOOKUP_MACHINE_NAMES[row["machine"]]
        searchable = " ".join((machine, *row.values())).casefold()
        item = {**row, "name": machine}
        number = row["number"]
        entries.append((number, searchable, item))
        by_number[number].append(item)
    index = _FruIndex(
        entries=tuple(entries),
        by_number=dict(by_number),
        all_items=tuple(by_number.items()),
    )
    with _CSV_CACHE_LOCK:
        _FRU_INDEX_CACHE[key] = (rows, index)
    return index


def _load_post_index(path) -> _PostIndex:
    """Return pre-indexed POST/diagnostic lookup structures tied to `_load_csv_rows(path)`."""
    key = os.fspath(path)
    rows = _load_csv_rows(key)
    with _CSV_CACHE_LOCK:
        cached = _POST_INDEX_CACHE.get(key)
        if cached is not None and cached[0] is rows:
            return cached[1]
    grouped_mt: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped_mt[row["mt"]].append(row)
    by_code: dict[str, list[dict[str, str]]] = defaultdict(list)
    for machine_rows in grouped_mt.values():
        for row in machine_rows:
            by_code[row["pattern"]].append(row)
    index = _PostIndex(
        rows=rows,
        by_mt={mt: tuple(machine_rows) for mt, machine_rows in grouped_mt.items()},
        all_groups=tuple(sorted(by_code.items())),
        uncovered=tuple(sorted(_LOOKUP_MACHINE_NAMES.keys() - grouped_mt.keys())),
    )
    with _CSV_CACHE_LOCK:
        _POST_INDEX_CACHE[key] = (rows, index)
    return index


_ENDPOINT_CACHE_CONTROL = {
    "index": "public, max-age=3600, stale-while-revalidate=86400",
    "parts_machine": "public, max-age=3600, stale-while-revalidate=86400",
    "library": "public, max-age=3600, stale-while-revalidate=86400",
    "about": "public, max-age=3600, stale-while-revalidate=86400",
    "models_workbench": "public, max-age=3600, stale-while-revalidate=86400",
    "robots_txt": "public, max-age=3600, stale-while-revalidate=86400",
    "sitemap_xml": "public, max-age=3600, stale-while-revalidate=86400",
    "model_spec": "public, max-age=86400",
    "fru_lookup": "public, max-age=300",
    "error_code_lookup": "public, max-age=300",
    "health": "no-store",
}


@app.before_request
def _redirect_to_canonical_host():
    """301 every other host (www.oldthinkpad.com, *.appspot.com) to SITE_URL.

    Otherwise search engines crawl each host as a separate copy of the site.
    Files under /static are served by App Engine and never reach this hook.
    """
    if request.path == "/health":
        return None
    host = (request.host or "").split(":")[0].lower()
    if not host or host == _CANONICAL_HOST or host in _LOCAL_HOSTS:
        return None
    path = request.full_path if request.query_string else request.path
    return redirect(SITE_URL + path, code=301)


@app.after_request
def _security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=(), payment=()",
    )
    # Skip CSP on raw PDFs in local dev so built-in browser PDF viewers are not blocked by object-src 'none'.
    if response.mimetype != "application/pdf":
        response.headers.setdefault("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
    if _IS_PROD:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if request.method in ("GET", "HEAD") and response.status_code == 200:
        cache_control = _ENDPOINT_CACHE_CONTROL.get(request.endpoint)
        if cache_control:
            response.headers.setdefault("Cache-Control", cache_control)
            if cache_control != "no-store" and not response.direct_passthrough:
                response.add_etag()
                response.make_conditional(request)
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Home page: the machine catalogue."""
    return render_template(
        "index.html",
        families=machine_families(),
        machine_count=len(MACHINES),
        pictured={
            m["mt"]: keep_units_together(m["pictured"]) for m in list_model_specs()
        },
        document_count=len(load_library_documents()),
    )


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/library")
def library():
    """Document library: every PDF under web/static/pdf/, grouped by category."""
    documents = load_library_documents()
    return render_template(
        "library.html",
        grouped_documents=group_library_documents(documents),
        total_count=len(documents),
    )


@app.route("/library/")
@app.route("/fru/")
@app.route("/error-codes/")
@app.route("/models/")
@app.route("/about/")
def trailing_slash_redirect():
    """Canonicalize trailing-slash top-level URLs without a trailing slash."""
    target = request.path.rstrip("/")
    if request.query_string:
        target = f"{target}?{request.query_string.decode('utf-8', 'ignore')}"
    return redirect(target, code=301)


@app.route("/fru")
def fru_lookup():
    """Search source listings, not a guarantee of compatibility."""
    query = request.args.get("q", "").strip()
    terms = query.casefold().split()
    number_query = re.sub(r"[\s-]", "", query).upper()
    exact_number = bool(
        re.fullmatch(r"[0-9]{2}[A-Z][0-9]{4}|[0-9]{7,8}[A-Z]?", number_query)
    )
    page = max(1, request.args.get("page", 1, type=int))
    fru_index = _load_fru_index(FRU_INDEX_PATH)
    if not query:
        items = fru_index.all_items
    elif exact_number:
        matched = fru_index.by_number.get(number_query)
        items = ((number_query, matched),) if matched else ()
    else:
        by_number = defaultdict(list)
        for number, searchable, item in fru_index.entries:
            if number == number_query or all(term in searchable for term in terms):
                by_number[number].append(item)
        items = list(by_number.items())
    page_size = 50
    start = (page - 1) * page_size
    total = len(items)
    return render_template(
        "fru.html",
        query=query,
        page=page,
        total=total,
        results=items[start : start + page_size],
        has_next=start + page_size < total,
    )


@app.route("/error-codes")
def error_code_lookup():
    query = request.args.get("q", "").strip()
    needle = post_codes.normalize(query)
    mt = request.args.get("mt", "")
    page = max(1, request.args.get("page", 1, type=int))
    names = _LOOKUP_MACHINE_NAMES
    post_index = _load_post_index(POST_INDEX_PATH)
    if not query and not mt:
        groups = post_index.all_groups
    elif not query:
        by_code = defaultdict(list)
        for row in post_index.by_mt.get(mt, ()):
            by_code[row["pattern"]].append(row)
        groups = sorted(by_code.items())
    else:
        source_rows = post_index.by_mt.get(mt, ()) if mt else post_index.rows
        matches = defaultdict(list)
        for row in source_rows:
            rank = post_codes.match_rank(needle, row["pattern"])
            if rank < 0:
                continue
            matches[row["mt"]].append({**row, "rank": rank})
        # A specific entry outranks the generic catch-all for this model/test,
        # but must not suppress a match for a different variant or diagnostic.
        for machine, rows in matches.items():
            best = {}
            for r in rows:
                key = (r["kind"], r["scope"])
                best[key] = min(r["rank"], best.get(key, r["rank"]))
            matches[machine] = [
                r for r in rows if r["rank"] == best[r["kind"], r["scope"]]
            ]
        groups = [
            (
                names[key],
                sorted(rows, key=lambda r: (r["rank"], r["scope"], r["entry"])),
            )
            for key, rows in sorted(matches.items(), key=lambda item: names[item[0]])
        ]
    size = 30
    start = (page - 1) * size
    total = len(groups)
    return render_template(
        "error_codes.html",
        query=query,
        mt=mt,
        page=page,
        names=names,
        groups=groups[start : start + size],
        total=total,
        has_next=start + size < total,
        uncovered=list(post_index.uncovered),
    )


@app.route("/parts/<code>/")
def parts_machine_slash(code: str):
    """Canonicalize trailing-slash machine URLs to /parts/<code>."""
    if not re.fullmatch(r"[0-9]{4}", code):
        abort(404)
    template_path = os.path.join(PARTS_TEMPLATES_DIR, f"{code}.html")
    if not os.path.isfile(template_path):
        abort(404)
    target = f"/parts/{code}"
    if request.query_string:
        target = f"{target}?{request.query_string.decode('utf-8', 'ignore')}"
    return redirect(target, code=301)


@app.route("/parts/<code>")
def parts_machine(code: str):
    """Render one machine's generated service reference (tools/partsgen)."""
    if not re.fullmatch(r"[0-9]{4}", code):
        abort(404)
    template_path = os.path.join(PARTS_TEMPLATES_DIR, f"{code}.html")
    if not os.path.isfile(template_path):
        abort(404)
    return render_template(f"parts/{code}.html")


@app.route("/models")
def models_workbench():
    """Experimental 3D workbench for the machines described in data/models/."""
    machines = list_model_specs()
    if not machines:
        abort(404)
    requested = request.args.get("mt", "2630")
    selected = next((m for m in machines if m["mt"] == requested), None)
    if selected is None:
        selected = next((m for m in machines if m["mt"] == "2630"), machines[0])
    return render_template("models.html", machines=machines, selected=selected)


@app.route("/api/models/<code>.json")
def model_spec(code: str):
    _, public_json = _load_model_entry(code)
    if public_json is None:
        abort(404)
    return Response(public_json, mimetype="application/json")


@app.route("/health")
def health():
    return Response("ok", status=200, mimetype="text/plain")


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(STATIC_DIR, "images"),
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
        max_age=7 * 24 * 3600,
    )


@app.errorhandler(404)
def page_not_found(_e):
    return render_template("404.html", requested_path=request.path), 404


@app.errorhandler(500)
def internal_server_error(_e):
    return render_template("500.html"), 500


@app.route("/robots.txt")
def robots_txt():
    body = (
        "User-agent: *\n"
        "Disallow: /api/\n"
        "Disallow: /health\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )
    return Response(body, mimetype="text/plain")


def _lastmod(*paths):
    """Date of the newest source file behind a URL, if its timestamp is plausible.

    Deployments do not always preserve modification times, so implausible ones
    (before 2000, or in the future) are left out rather than published.
    """
    times = [os.path.getmtime(path) for path in paths if os.path.isfile(path)]
    if not times:
        return None
    stamp = datetime.fromtimestamp(max(times), timezone.utc)
    if stamp.year < 2000 or stamp > datetime.now(timezone.utc) + timedelta(days=1):
        return None
    return stamp.date().isoformat()


def _template_path(name: str) -> str:
    return os.path.join(TEMPLATES_DIR, name)


def sitemap_entries():
    """[(absolute URL, lastmod date or None), ...] for every public HTML page.

    Raw IBM PDFs remain linked from /library and /parts/* but are omitted from
    the sitemap so crawl and indexing signal concentrates on the site's unique
    HTML service references.
    """
    entries = [
        ("/", _lastmod(_template_path("index.html"), __file__)),
        ("/library", _lastmod(_template_path("library.html"), LIBRARY_DOCS_PATH)),
        ("/fru", _lastmod(_template_path("fru.html"), FRU_INDEX_PATH)),
        ("/error-codes", _lastmod(_template_path("error_codes.html"), POST_INDEX_PATH)),
        ("/about", _lastmod(_template_path("about.html"))),
    ]
    if list_model_specs():
        model_files = [os.path.join(MODELS_DIR, f) for f in os.listdir(MODELS_DIR)]
        entries.append(
            ("/models", _lastmod(_template_path("models.html"), *model_files))
        )
    if os.path.isdir(PARTS_TEMPLATES_DIR):
        for fname in sorted(os.listdir(PARTS_TEMPLATES_DIR)):
            m = re.fullmatch(r"([0-9]{4})\.html", fname)
            if m:
                entries.append(
                    (
                        f"/parts/{m.group(1)}",
                        _lastmod(os.path.join(PARTS_TEMPLATES_DIR, fname)),
                    )
                )
    return [(SITE_URL + path, lastmod) for path, lastmod in entries]


@app.route("/sitemap.xml")
def sitemap_xml():
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod in sitemap_entries():
        stamp = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
        lines.append(f"  <url><loc>{xml_escape(loc)}</loc>{stamp}</url>")
    lines.append("</urlset>\n")
    return Response("\n".join(lines), mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="localhost", port=8083, debug=True)
