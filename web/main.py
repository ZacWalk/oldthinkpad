"""
OldThinkPad - Flask Application
A field guide to the IBM ThinkPad era (1991-1999),
served as a small static-ish site of pre-rendered service-reference pages.
https://oldthinkpad.com
"""

from datetime import date
from flask import Flask, render_template, abort, Response, url_for
import json
import os
import re
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

app = Flask(__name__)

SITE_URL = os.environ.get("SITE_URL", "https://oldthinkpad.com")

_IS_PROD = os.getenv("GAE_ENV", "").startswith("standard")


@app.context_processor
def inject_site_context():
    return {"current_year": date.today().year, "site_url": SITE_URL.rstrip("/")}


@app.after_request
def _security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=(), payment=()",
    )
    if _IS_PROD:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
PDF_DIR = os.path.join(BASE_DIR, "static", "pdf")
PARTS_TEMPLATES_DIR = os.path.join(BASE_DIR, "templates", "parts")
LIBRARY_DOCS_PATH = os.path.join(DATA_DIR, "library_documents.json")
PARTS_PDF_LINKS_PATH = os.path.join(DATA_DIR, "parts_pdf_links.json")

# ---------------------------------------------------------------------------
# Data loaders (lazy + cached)
# ---------------------------------------------------------------------------
_library_docs_cache = None
_parts_pdf_links_cache = None


def load_library_documents():
    """Return all PDFs under static/pdf/, merged with curated metadata."""
    # We load exactly from file each time so changes to JSON appear live.
    doc_map = {}
    if os.path.exists(LIBRARY_DOCS_PATH):
        try:
            with open(LIBRARY_DOCS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                doc_map = {
                    d["filename"]: d
                    for d in data.get("documents", [])
                    if "filename" in d
                }
        except (OSError, ValueError):
            pass

    documents = []
    if os.path.exists(PDF_DIR):
        for filename in sorted(os.listdir(PDF_DIR)):
            if not filename.lower().endswith(".pdf"):
                continue
            meta = doc_map.get(filename, {})
            if meta.get("alias_of"):
                continue
            documents.append({
                "filename": filename,
                "title": meta.get("title", filename.replace(".pdf", "").replace("_", " ")),
                "description": meta.get("description", ""),
                "category": meta.get("category", "Other Documents"),
                "pages": meta.get("pages"),
                "url": f"/static/pdf/{filename}",
            })

    return documents


def load_parts_pdf_links():
    """MT-code -> [pdf filenames] mapping (best-effort, optional)."""
    global _parts_pdf_links_cache
    if _parts_pdf_links_cache is None:
        data = {}
        if os.path.exists(PARTS_PDF_LINKS_PATH):
            try:
                with open(PARTS_PDF_LINKS_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = {
                        str(k): list(v) for k, v in loaded.items()
                        if isinstance(v, (list, tuple))
                    }
            except (OSError, ValueError):
                pass
        _parts_pdf_links_cache = data
    return _parts_pdf_links_cache


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Home page (parts service-reference landing)."""
    return render_template("index.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/library")
def library():
    """Document library: every PDF under web/static/pdf/, grouped by category."""
    docs = load_library_documents()
    grouped = {}
    for doc in docs:
        grouped.setdefault(doc.get("category") or "Other Documents", []).append(doc)

    preferred_order = [
        "PSREF / Withdrawal Books",
        "Hardware Maintenance Manuals",
        "Reference",
        "Marketing Materials",
        "Historical Documents",
        "Other Documents",
    ]
    ordered = [(c, grouped[c]) for c in preferred_order if c in grouped]
    seen = {c for c, _ in ordered}
    for c in sorted(grouped):
        if c not in seen:
            ordered.append((c, grouped[c]))

    return render_template(
        "library.html",
        documents=docs,
        grouped_documents=ordered,
        total_count=len(docs),
    )


@app.route("/parts/<code>")
@app.route("/parts/<code>/")
def parts_machine(code: str):
    """Render one MT's pre-generated single-page service document."""
    if not re.fullmatch(r"[0-9]{4}", code):
        abort(404)
    template_path = os.path.join(PARTS_TEMPLATES_DIR, f"{code}.html")
    if not os.path.isfile(template_path):
        abort(404)

    related_pdfs = []
    for fname in load_parts_pdf_links().get(code, []):
        if os.path.isfile(os.path.join(PDF_DIR, fname)):
            meta = next(
                (d for d in load_library_documents() if d["filename"] == fname),
                {"filename": fname, "title": fname, "description": "", "pages": None},
            )
            related_pdfs.append(meta)

    return render_template(f"parts/{code}.html", related_pdfs=related_pdfs)


@app.errorhandler(404)
def page_not_found(_e):
    return render_template("404.html"), 404


@app.route("/robots.txt")
def robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )
    return Response(body, mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap_xml():
    today = date.today().isoformat()
    urls = [
        (f"{SITE_URL}/", "1.0", "monthly"),
        (f"{SITE_URL}/library", "0.8", "monthly"),
        (f"{SITE_URL}/about", "0.5", "yearly"),
    ]
    if os.path.isdir(PARTS_TEMPLATES_DIR):
        for fname in sorted(os.listdir(PARTS_TEMPLATES_DIR)):
            m = re.fullmatch(r"([0-9]{4})\.html", fname)
            if m:
                urls.append((f"{SITE_URL}/parts/{m.group(1)}", "0.7", "yearly"))

    if os.path.isdir(PDF_DIR):
        for fname in sorted(os.listdir(PDF_DIR)):
            if fname.lower().endswith(".pdf"):
                urls.append((f"{SITE_URL}/static/pdf/{quote(fname)}", "0.6", "yearly"))

    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, priority, changefreq in urls:
        parts.append(
            f"  <url><loc>{xml_escape(loc)}</loc><lastmod>{today}</lastmod>"
            f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
        )
    parts.append("</urlset>\n")
    return Response("\n".join(parts), mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="localhost", port=8083, debug=True)
