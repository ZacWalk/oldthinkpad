"""The page shell around a machine's specifications and service sections."""

from __future__ import annotations

from datetime import date
from html import escape
import json
import re

from . import specs
from .pdf import document
from .render import Art, Context, pdf_url, render_part, start_here
from .sources import PSREF_PDF, Sources

SERVICE_MANUALS = "Hardware Maintenance Manuals"
# The first step of the breadcrumb trail, in the page and in its structured data.
ALL_MACHINES = ("All machines", "/")


def model_figure(model: dict | None) -> str:
    """The interactive 3D model, from the same partial the home page uses."""
    if not model:
        return ""
    from flask import render_template
    from web.main import app

    with app.test_request_context():
        return render_template("_parts_model.html", model=model).strip()


def _chip(
    href: str, label: str, detail: str = "", title: str = "", sheet: str = ""
) -> str:
    hint = f' title="{escape(title)}"' if title and title != label else ""
    data = f' data-sheet="{sheet}"' if sheet else ""
    extra = f' <span class="mt-chip-detail">{escape(detail)}</span>' if detail else ""
    return (
        f'<li><a href="{href}" target="_blank" rel="noopener"{hint}{data}>'
        f"{escape(label)}{extra}</a></li>"
    )


def psref_title(raw: str) -> str:
    """A PSREF bookmark less its withdrawal note; one sheet repeats its name in the bookmark."""
    return re.split(r"\s+-(?:\s+|$)", raw.strip())[0]


def psref_sheets(pages: tuple[int, ...], art: Art) -> tuple[list[str], list[str]]:
    """One chip per PSREF sheet, each opening its sheet in a popover (or as a plain link)."""
    if not pages:
        return [], []
    doc = document(PSREF_PDF)
    titles = {}
    for entry in doc.toc:
        titles.setdefault(entry.page, entry.title)
    chips, popovers = [], []
    for number in pages:
        src, width, height = art.sheet(doc.page(number))
        title = psref_title(titles.get(number, f"PSREF page {number}"))
        sheet = f"psref-{number}"
        chips.append(
            _chip(src, re.sub(r"^ThinkPad\s+", "", title), title=title, sheet=sheet)
        )
        popovers.append(
            f'<div class="psref-pop" id="{sheet}" popover aria-label="IBM PSREF sheet: {escape(title)}">'
            f'<figure><img src="{src}" width="{round(width)}" height="{round(height)}" loading="lazy" '
            f'decoding="async" alt="IBM PSREF sheet: {escape(title)}">'
            f"<figcaption><span>{escape(title)}, PSREF page {number}</span>"
            f'<a href="{pdf_url(PSREF_PDF, number)}" target="_blank" rel="noopener">Open in the PDF</a>'
            f'<button type="button" popovertarget="{sheet}" popovertargetaction="hide">Close</button>'
            f"</figcaption></figure></div>"
        )
    return chips, popovers


def documents_list(
    mt: str, sources: Sources, library: list[dict], parts, art: Art
) -> str:
    """Source documents as rows of compact links: manuals, other documents and PSREF sheets."""
    entries = {entry["filename"]: entry for entry in library}

    def title(name: str) -> str:
        return entries.get(name, {}).get("title") or name

    manuals, others = [], []
    # The PSREF book is reached through its sheets when the machine has any.
    seen = {PSREF_PDF} if sources.psref else set()
    for part in parts:
        name = part.doc.filename
        manuals.append(
            _chip(
                pdf_url(name, part.first),
                part.part.label,
                f"pp. {part.first}–{part.last}",
                title(name),
            )
        )
        seen.add(name)
    extra = list(sources.related) + [
        e["filename"]
        for e in library
        if mt in e.get("machines", []) and not e.get("alias_of")
    ]
    for name in extra:
        if name in seen:
            continue
        seen.add(name)
        manual = entries.get(name, {}).get("category") == SERVICE_MANUALS
        (manuals if manual else others).append(_chip(pdf_url(name), title(name)))
    chips, popovers = psref_sheets(sources.psref, art)
    rows = [
        (label, items)
        for label, items in (
            ("Service manuals", manuals),
            ("Other documents", others),
            ("IBM PSREF sheets", chips),
        )
        if items
    ]
    if not rows:
        return ""
    body = "".join(
        f'<div><dt>{label}</dt><dd><ul class="mt-chips">{"".join(items)}</ul></dd></div>'
        for label, items in rows
    )
    return (
        '<section class="mt-sources" id="documents" aria-labelledby="documents-heading">'
        f'<h2 id="documents-heading">Source documents</h2><dl>{body}</dl>'
        + "".join(popovers)
        + "</section>"
    )


def describe(machine, parts) -> str:
    what = (
        "specs and IBM PSREF sheets."
        if not parts
        else "specs, FRU parts lists, removal steps, error codes and IBM manuals."
    )
    return f"{machine.name} (MT {machine.type_label}): {what}"


def headline(machine) -> str:
    return f"{machine.name} (MT {machine.type_label}) Service Guide"


def structured_data(machine, parts, library: list[dict], model: dict | None) -> str:
    """JSON-LD for search engines: the page as a TechArticle about the machine, the IBM
    manuals it is built from, and its breadcrumbs. Every value repeats what the page shows.
    """
    from web.main import SITE_AUTHOR, SITE_URL

    url = SITE_URL + machine.url
    titles = {
        entry["filename"]: entry.get("title") or entry["filename"] for entry in library
    }
    article = {
        "@type": "TechArticle",
        "headline": headline(machine),
        "description": describe(machine, parts),
        "url": url,
        "mainEntityOfPage": url,
        "inLanguage": "en",
        "dateModified": date.today().isoformat(),
        # A Product would make Google expect offers or reviews for a machine nobody sells.
        "about": {
            "@type": "Thing",
            "name": machine.name,
            "alternateName": f"IBM machine type {machine.type_label}",
        },
        "author": SITE_AUTHOR,
        "isPartOf": {
            "@type": "WebSite",
            "@id": f"{SITE_URL}/#website",
            "name": "OldThinkPad",
            "url": f"{SITE_URL}/",
        },
    }
    if model:
        article["image"] = f"{SITE_URL}/static/images/models/{machine.mt}-720.webp"
    manuals = dict.fromkeys(part.doc.filename for part in parts)
    if manuals:
        article["isBasedOn"] = [
            {
                "@type": "DigitalDocument",
                "name": titles.get(name, name),
                "url": SITE_URL + pdf_url(name),
                "encodingFormat": "application/pdf",
                "publisher": {"@type": "Organization", "name": "IBM"},
            }
            for name in manuals
        ]
    crumbs = {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": 1,
                "name": ALL_MACHINES[0],
                "item": SITE_URL + ALL_MACHINES[1],
            },
            {"@type": "ListItem", "position": 2, "name": machine.name},
        ],
    }
    text = json.dumps(
        {"@context": "https://schema.org", "@graph": [article, crumbs]},
        ensure_ascii=False,
    )
    # Escaped as Flask's tojson does, so no value can end the script element early.
    text = text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/ld+json">{text}</script>'


def page(
    machine,
    family: str,
    model: dict | None,
    rows: list[dict],
    sources: Sources,
    parts,
    library: list[dict],
    art: Art,
) -> str:
    mt = machine.mt
    types = machine.types or (mt,)
    enriched = specs.enrich(rows, parts)
    matrix = specs.matrix(enriched)
    if not matrix:
        matrix = specs.matrix(*specs.overview(parts, machine.name))
    codes = specs.model_codes(rows, types)
    specs.prune_overviews(parts)
    ctx = Context(parts, art)
    anchors = [part.part.prefix.rstrip("-") or "service-manual" for part in parts]
    anchors = [ctx.unique(a) for a in anchors]
    spec_section = ""
    if matrix or codes:
        spec_section = (
            '<section class="doc-group" id="specifications" aria-labelledby="specifications-heading">'
            '<h2 class="doc-section-title" id="specifications-heading">Specifications</h2>'
            f'<div class="page-body">\n{matrix}\n{codes}\n</div></section>'
        )
    triage = start_here(parts, mt)
    docs = documents_list(mt, sources, library, parts, art)
    body = "\n".join(
        render_part(part, ctx, anchor) for part, anchor in zip(parts, anchors)
    )
    # Start here's search box finds the manual's sections, so there is no separate contents list.
    manual = f'<div class="mt-doc">\n{body}\n</div>' if body else ""
    name = escape(machine.name)
    title = f"{escape(headline(machine))} – OldThinkPad"
    description = escape(describe(machine, parts))
    years = f" · {escape(machine.years)}" if machine.years else ""
    return f"""{{% extends "base.html" %}}
{{% block title %}}{title}{{% endblock %}}
{{% block meta_description %}}
  <meta name="description" content="{description}">
{{% endblock %}}
{{% block og_tags %}}
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
{{% endblock %}}
{{% block head %}}<link rel="stylesheet" href="{{{{ asset_url('css/service.css') }}}}">
{{% raw %}}{structured_data(machine, parts, library, model)}{{% endraw %}}{{% endblock %}}
{{% block content %}}
{{% raw %}}
<!-- Generated by tools/partsgen from golden.csv and the IBM PDFs. Do not edit by hand. -->
<nav class="breadcrumbs" aria-label="Breadcrumb">
<ol>
<li><a href="{ALL_MACHINES[1]}">{escape(ALL_MACHINES[0])}</a></li>
<li aria-current="page">{name}</li>
</ol>
</nav>
<header class="mt-header">
<span class="mt-cat">{escape(family)}</span>
<h1>{name}</h1>
<p class="mt-sub">Machine Type <strong>{escape(machine.type_label)}</strong>{years}</p>
{model_figure(model)}
{triage}
</header>
{spec_section}
{docs}
{manual}
{{% endraw %}}
{{% endblock %}}
"""
