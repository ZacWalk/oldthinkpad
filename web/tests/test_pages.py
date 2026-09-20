"""Rendered-page regression checks. Run from the repository root with unittest."""

import base64
from collections import Counter
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import unittest
from unittest import mock
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Doctype
import yaml

from tools.partsgen.sources import SOURCES
from web.main import (
    FRU_INDEX_PATH,
    LIBRARY_CATEGORIES,
    LIBRARY_DOCS_PATH,
    MACHINES,
    MACHINES_BY_MT,
    PDF_DIR,
    app,
    format_file_size,
    keep_units_together,
    load_library_documents,
    load_model_spec,
)

WEB_DIR = Path(app.root_path)
PARTS_DIR = WEB_DIR / "templates" / "parts"
PUBLIC_ROUTES = ("/", "/about", "/library", "/fru", "/error-codes", "/models")
ERROR_ROUTES = ("/missing-page", "/parts/not-a-machine", "/parts/0000")


class SitePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = app.test_client()
        cls.parts = sorted(PARTS_DIR.glob("*.html"))
        cls.routes = (*PUBLIC_ROUTES, *(f"/parts/{path.stem}" for path in cls.parts))
        cls.responses = {
            route: cls.client.get(route) for route in (*cls.routes, *ERROR_ROUTES)
        }
        cls.pages = {
            route: BeautifulSoup(response.data, "html.parser")
            for route, response in cls.responses.items()
        }

    def test_every_template_is_covered(self) -> None:
        expected = {
            "base.html",
            "index.html",
            "about.html",
            "library.html",
            "fru.html",
            "error_codes.html",
            "models.html",
            "404.html",
            "500.html",
            "_site_cards.html",
            "_site_menu.html",
            "_model_image.html",
            "_parts_model.html",
        }
        expected.update(f"parts/{path.name}" for path in self.parts)
        actual = {
            path.relative_to(WEB_DIR / "templates").as_posix()
            for path in (WEB_DIR / "templates").rglob("*.html")
        }
        self.assertEqual(actual, expected)
        self.assertTrue(self.parts, "The machine reference catalog must not be empty.")

    def test_routes_and_document_shell(self) -> None:
        for route, page in self.pages.items():
            with self.subTest(route=route):
                self.assertEqual(
                    self.responses[route].status_code,
                    404 if route in ERROR_ROUTES else 200,
                )
                self.assertTrue(
                    any(isinstance(node, Doctype) for node in page.contents)
                )
                self.assertEqual(page.html.get("lang"), "en")
                self.assertEqual(len(page.find_all("main")), 1)
                self.assertEqual(len(page.find_all("h1")), 1)
                self.assertGreater(len(page.title.get_text(strip=True)), 12)
                description = page.find("meta", attrs={"name": "description"})
                self.assertIsNotNone(description)
                self.assertGreater(len(description["content"]), 40)
                self.assertIsNotNone(page.find("meta", property="og:title"))
                self.assertIsNotNone(page.find("meta", property="og:description"))
                self.assertEqual(page.select_one(".skip-link")["href"], "#main-content")
                self.assertEqual(page.select_one("main")["id"], "main-content")
                self.assertEqual(page.select_one("main")["tabindex"], "-1")
                self.assertIsNotNone(page.find("nav", attrs={"aria-label": "Primary"}))
                self.assertIsNotNone(page.find("nav", attrs={"aria-label": "Footer"}))

    def test_top_level_titles_identify_the_page_subject(self) -> None:
        expected = {
            "/": "Vintage IBM ThinkPad Manuals & Service References | OldThinkPad",
            "/library": "IBM ThinkPad Manuals & Document Library | OldThinkPad",
            "/fru": "IBM ThinkPad FRU Part Number Lookup | OldThinkPad",
            "/error-codes": "IBM ThinkPad Numeric Error Code Lookup | OldThinkPad",
            "/models": "Experimental ThinkPad 3D Models | OldThinkPad",
            "/about": "About the Vintage ThinkPad Archive | OldThinkPad",
        }
        for route, title in expected.items():
            with self.subTest(route=route):
                page = self.pages[route]
                self.assertEqual(page.title.get_text(strip=True), title)
                self.assertEqual(
                    page.find("meta", property="og:title")["content"], title
                )

    def test_social_titles_match_the_rendered_page_title(self) -> None:
        for route in self.routes:
            with self.subTest(route=route):
                page = self.pages[route]
                twitter = page.find("meta", attrs={"name": "twitter:title"})
                assert twitter is not None
                self.assertEqual(twitter["content"], page.title.get_text(strip=True))

    def test_unique_ids_and_accessibility_references(self) -> None:
        for route, page in self.pages.items():
            with self.subTest(route=route):
                ids = Counter(tag["id"] for tag in page.select("[id]"))
                self.assertEqual([name for name, count in ids.items() if count > 1], [])
                for attribute in (
                    "aria-controls",
                    "aria-labelledby",
                    "aria-describedby",
                ):
                    for element in page.find_all(attrs={attribute: True}):
                        for target in element[attribute].split():
                            self.assertIn(target, ids, f"{route}: {attribute}={target}")

    def test_local_links_and_assets(self) -> None:
        checked_routes = {}
        for route, page in self.pages.items():
            for element in page.select(
                "a[href], img[src], script[src], link[rel=stylesheet]"
            ):
                value = element.get("href", element.get("src", ""))
                with self.subTest(route=route, url=value):
                    self.assertTrue(value.strip(), "Empty link or asset URL")
                    url = urlsplit(urljoin(f"http://localhost{route}", value))
                    if url.scheme not in ("http", "https") or url.netloc != "localhost":
                        continue
                    target_path = unquote(url.path)
                    if target_path.startswith("/static/"):
                        self.assertTrue(
                            (WEB_DIR / target_path.lstrip("/")).is_file(),
                            f"{route}: missing local asset {target_path}",
                        )
                        continue
                    if target_path in self.responses:
                        response = self.responses[target_path]
                    else:
                        if target_path not in checked_routes:
                            checked_routes[target_path] = self.client.get(target_path)
                        response = checked_routes[target_path]
                    expected = (
                        404 if target_path == route and route in ERROR_ROUTES else 200
                    )
                    self.assertEqual(response.status_code, expected)
                    if url.fragment:
                        target_page = self.pages.get(target_path)
                        if target_page is None:
                            target_page = BeautifulSoup(response.data, "html.parser")
                        self.assertIsNotNone(
                            target_page.find(id=unquote(url.fragment)),
                            f"{route}: broken fragment {value}",
                        )

    def test_accessible_images_controls_and_new_windows(self) -> None:
        for route, page in self.pages.items():
            with self.subTest(route=route):
                for image in page.find_all("img"):
                    self.assertTrue(
                        image.has_attr("alt"), f"{route}: {image.get('src')}"
                    )
                for control in page.select(
                    "input:not([type=hidden]), select, textarea"
                ):
                    control_id = control.get("id")
                    label = (
                        page.find("label", attrs={"for": control_id})
                        if control_id
                        else None
                    )
                    self.assertTrue(
                        label
                        or control.find_parent("label")
                        or control.get("aria-label")
                        or control.get("aria-labelledby"),
                        f"{route}: unlabeled {control.name} {control_id}",
                    )
                for button in page.find_all("button"):
                    self.assertIn(button.get("type"), ("button", "submit", "reset"))
                    self.assertTrue(
                        button.get_text(strip=True) or button.get("aria-label")
                    )
                for link in page.select('a[target="_blank"]'):
                    self.assertIn("noopener", link.get("rel", []))

    def test_primary_navigation_current_page(self) -> None:
        for route in PUBLIC_ROUTES:
            with self.subTest(route=route):
                current = self.pages[route].select(
                    '.main-nav details[data-site-menu] a[aria-current="page"]'
                )
                self.assertEqual(len(current), 1)
                self.assertEqual(current[0]["href"], route)

    def test_catalogue_links_to_every_machine_once(self) -> None:
        links = [
            link["href"]
            for link in self.pages["/"].select('#machine-catalog a[href^="/parts/"]')
        ]
        self.assertCountEqual(links, [f"/parts/{path.stem}" for path in self.parts])

    def test_home_cards_are_concise_accessible_links(self) -> None:
        cards = self.pages["/"].select("li.machine-card")
        self.assertEqual(len(cards), len(self.parts))
        for card in cards:
            links = card.find_all("a")
            with self.subTest(card=card.get_text(" ", strip=True)[:40]):
                # One link per card, named by its heading only; the card's other
                # text is read as ordinary content, not as one long link name.
                self.assertEqual(len(links), 1)
                self.assertEqual(
                    links[0].find_parent("h4"), card.select_one("h4.machine-card-title")
                )
                for image in card.find_all("img"):
                    self.assertEqual(image["alt"], "")

    def test_catalogue_matches_the_reference_pages(self) -> None:
        self.assertCountEqual(
            [machine.mt for machine in MACHINES], [path.stem for path in self.parts]
        )
        cards = {
            link["href"]: link.get_text(strip=True)
            for link in self.pages["/"].select("a.machine-card-link")
        }
        for machine in MACHINES:
            with self.subTest(mt=machine.mt):
                heading = self.pages[machine.url].find("h1").get_text(" ", strip=True)
                self.assertEqual(" ".join(heading.split()), machine.name)
                self.assertEqual(cards[machine.url], machine.name)
                if machine.years:
                    self.assertRegex(machine.years, r"^(19[89]\d)(–\d\d)?$")

    def test_card_and_parts_header_show_the_named_workbench_model(self) -> None:
        cards = {
            card.select_one(".machine-card-link")["href"]: card
            for card in self.pages["/"].select(".machine-card")
        }
        for machine in MACHINES:
            with self.subTest(mt=machine.mt):
                card = cards[machine.url]
                page = self.pages[machine.url]
                if load_model_spec(machine.mt) is None:
                    self.assertIsNone(card.find("img"))
                    self.assertIsNone(page.select_one(".mt-header figure.mt-model"))
                    continue

                label = load_model_spec(machine.mt)["configurations"][0]["label"]
                card_figure = card.select_one("figure")
                header = page.select_one(".mt-header figure.mt-model")
                self.assertIsNotNone(card_figure)
                self.assertEqual(
                    " ".join(card_figure.figcaption.stripped_strings).replace(
                        "\u00a0", " "
                    ),
                    label,
                )
                self.assertIn(label, header.figcaption.get_text(" ", strip=True))
                self.assertIn("3D reconstruction", header.figcaption.get_text())
                self.assertIn("sr-only", header.figcaption["class"])
                self.assertEqual(
                    header.select_one(".mt-turntable")["data-mt"], machine.mt
                )
                # The icon row sits in the 3D panel; its buttons wait for the live model.
                tools = header.select_one(".mt-turntable > .mt-orbit-tools")
                self.assertIsNotNone(tools)
                self.assertFalse(tools.has_attr("hidden"))
                self.assertTrue(
                    all(button.has_attr("hidden") for button in tools.select("button"))
                )
                self.assertEqual(
                    bool(header.select_one('[data-view="fold"]')), machine.mt == "2630"
                )
                self.assertIsNone(page.select_one(".mt-header img:not(.model-render)"))
                self.assertIsNotNone(
                    page.select_one('script[type="module"][src*="/inline.js"]')
                )
                link = urlsplit(header.a["href"])
                self.assertEqual(
                    (link.path, parse_qs(link.query)), ("/models", {"mt": [machine.mt]})
                )
                for figure in (card_figure, header):
                    image = figure.img
                    prefix = f"/static/images/models/{machine.mt}-"
                    self.assertEqual(image["src"], f"{prefix}360.webp")
                    self.assertEqual(
                        [entry.strip() for entry in image["srcset"].split(",")],
                        [f"{prefix}{w}.webp {w}w" for w in (360, 720)],
                    )
                for w in (360, 720):
                    path = (
                        WEB_DIR
                        / "static"
                        / "images"
                        / "models"
                        / f"{machine.mt}-{w}.webp"
                    )
                    with path.open("rb") as image_file:
                        self.assertEqual(image_file.read(12)[8:], b"WEBP")

    def test_brand_art_links_to_the_butterfly_and_keeps_real_alpha(self) -> None:
        hero = self.pages["/"].select_one(".home-hero-art")
        self.assertEqual(hero.select_one(".mt-turntable")["data-mt"], "2630")
        self.assertIsNotNone(
            hero.select_one('.mt-orbit-tools[hidden] button[data-view="fold"]')
        )
        self.assertIsNotNone(hero.select_one("figcaption.sr-only .mt-orbit-hint"))
        self.assertFalse(hero.select("figcaption a"))
        self.assertEqual(
            {b["aria-label"] for b in hero.select("button")},
            {"Rotate left", "Rotate right", "Fold keyboard", "Reset view"},
        )
        self.assertIsNotNone(
            self.pages["/"].select_one('script[type="module"][src*="/inline.js"]')
        )
        for item in hero.img["srcset"].split(","):
            url, width = item.split()
            data = (WEB_DIR / url.lstrip("/")).read_bytes()
            self.assertTrue(url.endswith(f"-{width[:-1]}.webp"))
            self.assertEqual(data[8:16], b"WEBPVP8X")
            self.assertTrue(data[20] & 0x10, f"No alpha channel in {url}")

    def test_workbench_poster_matches_the_requested_family_without_javascript(
        self,
    ) -> None:
        for query, mt in (
            ("", "2630"),
            ("?mt=2523", "2523"),
            ("?mt=2620&variant=360c", "2620"),
            ("?mt=0000", "2630"),
        ):
            with self.subTest(query=query):
                page = BeautifulSoup(
                    self.client.get(f"/models{query}").data, "html.parser"
                )
                rail = page.select_one("#machine-rail")
                links = rail.select("a[data-mt]")
                self.assertCountEqual(
                    [link["data-mt"] for link in links],
                    [m.mt for m in MACHINES if load_model_spec(m.mt)],
                )
                self.assertEqual(
                    [a["data-mt"] for a in rail.select("[aria-current]")], [mt]
                )
                for link in links:
                    self.assertEqual(link["href"], f"/models?mt={link['data-mt']}")
                    self.assertIn(f"/{link['data-mt']}-360.webp", link.img["src"])
                self.assertIsNone(page.select_one("#workbench select"))
                poster = page.select_one("#viewer-placeholder")
                self.assertTrue(poster.img["src"].endswith(f"/{mt}-360.webp"))
                self.assertIn(
                    load_model_spec(mt)["configurations"][0]["label"],
                    poster.get_text(" ", strip=True),
                )
                self.assertEqual(poster.a["href"], f"/parts/{mt}")
                # The toolbar always links back to the machine's service page.
                service = page.select_one("#workbench .mw-toolbar a#service-page")
                self.assertEqual(service["href"], f"/parts/{mt}")
                self.assertIn(MACHINES_BY_MT[mt].name, service["aria-label"])
                self.assertEqual(
                    {link["data-page"] for link in links},
                    {f"/parts/{link['data-mt']}" for link in links},
                )

    def test_main_page_images_reserve_their_space(self) -> None:
        for route in (*PUBLIC_ROUTES, ERROR_ROUTES[0]):
            for image in self.pages[route].find_all("img"):
                with self.subTest(route=route, src=image.get("src")):
                    self.assertTrue(image.get("width") and image.get("height"))
                    asset_path = unquote(urlsplit(image["src"]).path).lstrip("/")
                    self.assertTrue((WEB_DIR / asset_path).is_file())

    def test_library_retains_every_document(self) -> None:
        documents = load_library_documents()
        links = [
            link["href"] for link in self.pages["/library"].select(".library-doc h3 a")
        ]
        self.assertCountEqual(links, [document["url"] for document in documents])
        self.assertIsNotNone(self.pages["/library"].select_one("#library-result-count"))
        self.assertIsNotNone(
            self.pages["/library"].select_one("#library-empty[hidden]")
        )

    def test_library_links_every_pdf_file(self) -> None:
        linked = {
            unquote(link["href"]) for link in self.pages["/library"].select("a[href]")
        }
        for pdf in Path(PDF_DIR).glob("*.pdf"):
            with self.subTest(pdf=pdf.name):
                self.assertIn(f"/static/pdf/{pdf.name}", linked)

    def test_library_metadata_is_complete(self) -> None:
        entries = json.loads(Path(LIBRARY_DOCS_PATH).read_text(encoding="utf-8"))[
            "documents"
        ]
        names = [entry["filename"] for entry in entries]
        self.assertEqual(
            [name for name, count in Counter(names).items() if count > 1], []
        )
        self.assertCountEqual(names, [pdf.name for pdf in Path(PDF_DIR).glob("*.pdf")])
        categories = {category.key for category in LIBRARY_CATEGORIES}
        machine_types = {machine.mt for machine in MACHINES}
        for entry in entries:
            with self.subTest(pdf=entry["filename"]):
                self.assertIn(entry["category"], categories)
                self.assertTrue(entry["title"].strip())
                self.assertIsInstance(entry["pages"], int)
                self.assertGreater(entry["pages"], 0)
                self.assertLessEqual(set(entry.get("machines", [])), machine_types)
                if entry.get("alias_of"):
                    self.assertIn(entry["alias_of"], names)
                else:
                    self.assertTrue(entry.get("description", "").strip())

    def test_sitemap_and_robots(self) -> None:
        robots = self.client.get("/robots.txt").get_data(as_text=True)
        self.assertIn("Sitemap: https://", robots)
        self.assertIn("Disallow: /api/", robots)
        self.assertIn("Disallow: /health", robots)
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        root = ElementTree.fromstring(response.data)
        paths = [
            urlsplit(loc.text).path for loc in root.findall("s:url/s:loc", namespace)
        ]
        self.assertEqual(
            [path for path, count in Counter(paths).items() if count > 1], []
        )
        expected = set(self.routes)
        self.assertEqual(set(paths), expected)
        for lastmod in root.findall("s:url/s:lastmod", namespace):
            self.assertLessEqual(date.fromisoformat(lastmod.text), date.today())

    def test_static_pdf_handlers_publish_canonical_hints(self) -> None:
        config = yaml.safe_load((WEB_DIR / "app.yaml").read_text(encoding="utf-8"))
        aliases = {
            alias["filename"]: document["filename"]
            for document in load_library_documents()
            for alias in document["aliases"]
        }
        expected = {
            filename: filename
            for filename in (
                "vol4hmm.pdf",
                "37l2095.pdf",
                "1970-1984.pdf",
                "1996-1999.pdf",
            )
        }
        expected.update(aliases)
        for filename, canonical in expected.items():
            path = f"/static/pdf/{filename}"
            with self.subTest(path=path):
                handler = next(
                    item
                    for item in config["handlers"]
                    if re.fullmatch(item["url"] + r"(?:/.*)?", path)
                )
                self.assertEqual(handler.get("static_files"), f"static/pdf/{filename}")
                self.assertTrue(
                    re.fullmatch(handler["upload"], f"static/pdf/{filename}")
                )
                self.assertEqual(handler["mime_type"], "application/pdf")
                self.assertEqual(handler["secure"], "always")
                self.assertEqual(
                    handler["http_headers"]["Link"],
                    f'<https://oldthinkpad.com/static/pdf/{canonical}>; rel="canonical"',
                )

    def test_other_hosts_redirect_to_the_canonical_site(self) -> None:
        response = self.client.get(
            "/library?q=700", base_url="https://www.oldthinkpad.com"
        )
        self.assertEqual(response.status_code, 301)
        self.assertEqual(
            response.headers["Location"], "https://oldthinkpad.com/library?q=700"
        )
        response = self.client.get("/", base_url="https://oldthinkpad.com")
        self.assertEqual(response.status_code, 200)

    def test_site_icons(self) -> None:
        response = self.client.get("/favicon.ico")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/vnd.microsoft.icon")
        page = self.pages["/"]
        for link in page.select('link[rel~="icon"], link[rel="apple-touch-icon"]'):
            path = urlsplit(link["href"]).path
            if path.startswith("/static/"):
                self.assertTrue((WEB_DIR / path.lstrip("/")).is_file(), path)
        image = page.find("meta", property="og:image")["content"]
        self.assertTrue((WEB_DIR / urlsplit(image).path.lstrip("/")).is_file())

    def test_reference_structure_and_progressive_enhancement(self) -> None:
        for path in self.parts:
            route = f"/parts/{path.stem}"
            page = self.pages[route]
            with self.subTest(route=route):
                self.assertIsNotNone(page.select_one(".breadcrumbs"))
                self.assertIsNotNone(
                    page.select_one("details[data-site-menu]:not([open]) > summary")
                )
                has_manual = page.select_one(".doc-manual") is not None
                # Start here's section search replaces a contents list; it waits for JavaScript.
                self.assertIsNone(page.select_one(".mt-toc-side, .mt-layout"))
                search = page.select_one("#start-here .mt-find")
                self.assertEqual(search is not None, has_manual)
                if has_manual:
                    self.assertTrue(search.has_attr("hidden"))
                    self.assertIs(search.parent, page.select_one("#start-here"))
                    self.assertIsNone(search.find_next_sibling())
                    box = search.select_one('input[role="combobox"]')
                    results = page.find(id=box["aria-controls"])
                    self.assertEqual(results.get("role"), "listbox")
                    self.assertTrue(results.has_attr("hidden"))
                    self.assertIsNone(page.select_one("#start-here h2, #start-here h3"))
                self.assertIsNotNone(
                    page.select_one('script[src*="/reference.js"][defer]')
                )
                for link in page.select('#start-here a[href^="#"]'):
                    target_id = unquote(link["href"][1:])
                    self.assertIsNotNone(
                        page.find(id=target_id),
                        f"{route}: broken Start here link {link['href']}",
                    )
                for table in page.select(".page-body table"):
                    self.assertIsNotNone(
                        table.find_parent(class_="table-scroll"),
                        f"{route}: table without a scroll container",
                    )

    def test_canonical_urls_for_reference_aliases(self) -> None:
        for route in (f"/parts/{p.stem}" for p in self.parts):
            with self.subTest(route=route):
                response = self.client.get(route + "/")
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response.headers["Location"], route)

    def test_lookup_pages_noindex_filtered_and_paginated_views(self) -> None:
        for path in ("/fru", "/error-codes"):
            with self.subTest(path=path):
                page = self.pages[path]
                self.assertIsNone(page.find("meta", attrs={"name": "robots"}))
        for path in (
            "/fru?q=95F4878",
            "/fru?page=2",
            "/error-codes?q=161",
            "/error-codes?mt=2630",
            "/error-codes?page=2",
        ):
            with self.subTest(path=path):
                page = BeautifulSoup(self.client.get(path).data, "html.parser")
                robots = page.find("meta", attrs={"name": "robots"})
                self.assertIsNotNone(robots)
                self.assertEqual(robots["content"], "noindex, follow")

    def test_reference_structured_data_repeats_what_the_page_shows(self) -> None:
        for machine in MACHINES:
            page = self.pages[machine.url]
            with self.subTest(mt=machine.mt):
                scripts = page.select('script[type="application/ld+json"]')
                self.assertEqual(len(scripts), 1)
                nodes = {
                    node["@type"]: node
                    for node in json.loads(scripts[0].string)["@graph"]
                }
                article = nodes["TechArticle"]
                self.assertEqual(
                    f'{article["headline"]} – OldThinkPad',
                    page.title.get_text(strip=True),
                )
                self.assertEqual(
                    article["description"],
                    page.find("meta", attrs={"name": "description"})["content"],
                )
                self.assertEqual(article["about"]["name"], machine.name)
                self.assertEqual(article["author"]["@id"], "https://zacwalk.com/#zac")
                self.assertTrue(
                    (WEB_DIR / urlsplit(article["image"]).path.lstrip("/")).is_file()
                )
                self.assertEqual(
                    [
                        item["name"]
                        for item in nodes["BreadcrumbList"]["itemListElement"]
                    ],
                    [
                        " ".join(item.get_text(" ", strip=True).split())
                        for item in page.select(".breadcrumbs li")
                    ],
                )
                # The manuals cited are the ones the page is built from and links to.
                linked = {
                    urlsplit(link["href"]).path
                    for link in page.select('#documents a[href^="/static/pdf/"]')
                }
                manuals = article.get("isBasedOn", [])
                self.assertEqual(
                    bool(manuals), page.select_one(".doc-manual") is not None
                )
                for manual in manuals:
                    self.assertIn(urlsplit(manual["url"]).path, linked)

    def test_part_notices_keep_the_english_warnings_without_translations(self) -> None:
        for path in self.parts:
            with self.subTest(machine=path.stem):
                page = self.pages[f"/parts/{path.stem}"]
                self.assertFalse(page.select(".mt-doc [lang]:not([lang|=en])"))

    def test_parts_pdf_links_reference_existing_document_pages(self) -> None:
        documents = json.loads(Path(LIBRARY_DOCS_PATH).read_text(encoding="utf-8"))[
            "documents"
        ]
        page_counts = {
            document["filename"]: document["pages"] for document in documents
        }
        for path in self.parts:
            route = f"/parts/{path.stem}"
            page = self.pages[route]
            for link in page.select('a[href^="/static/pdf/"]'):
                url = urlsplit(link["href"])
                if not url.fragment.startswith("page="):
                    continue
                with self.subTest(route=route, href=link["href"]):
                    match = re.fullmatch(r"page=(\d+)", url.fragment)
                    self.assertIsNotNone(match, "PDF page fragments must be page=N")
                    filename = Path(unquote(url.path)).name
                    self.assertEqual(url.path, f"/static/pdf/{filename}")
                    self.assertIn(filename, page_counts)
                    self.assertTrue((Path(PDF_DIR) / filename).is_file())
                    page_number = int(match.group(1))
                    self.assertGreaterEqual(page_number, 1)
                    self.assertLessEqual(page_number, page_counts[filename])

    def test_added_volume_one_machines_link_to_their_chapter(self) -> None:
        chapters = {
            "2614": 59,
            "8573": 157,
            "2618": 217,
            "3550": 327,
            "3545": 351,
            "3546": 401,
        }
        for mt, page_number in chapters.items():
            with self.subTest(machine=mt):
                page = self.pages[f"/parts/{mt}"]
                self.assertIsNotNone(
                    page.select_one(
                        f'#documents a[href="/static/pdf/tpvol1.pdf#page={page_number}"]'
                    )
                )

    def test_generated_part_drawings_and_figure_legends_are_valid(self) -> None:
        art_dir = WEB_DIR / "static" / "images" / "parts"
        assets = sorted(art_dir.rglob("*.svg"))
        self.assertTrue(assets, "Generated parts drawings must not be empty.")
        for asset in assets:
            with self.subTest(svg=asset.relative_to(art_dir).as_posix()):
                root = ElementTree.parse(asset).getroot()
                self.assertTrue(
                    root.findall(".//{*}path") or root.findall(".//{*}text"), asset.name
                )
                self.assertFalse(root.findall(".//{*}image"), asset.name)

        for path in self.parts:
            route = f"/parts/{path.stem}"
            page = self.pages[route]
            for image in page.select("figure.hmm-figure img"):
                with self.subTest(route=route, src=image.get("src")):
                    src = image.get("src", "")
                    self.assertRegex(src, r"^/static/images/parts/.+\.svg$")
                    self.assertTrue((WEB_DIR / src.lstrip("/")).is_file())
                    self.assertTrue(image.get("width", "").strip())
                    self.assertTrue(image.get("height", "").strip())
                    self.assertTrue(image.get("alt", "").strip())
                    link = image.find_parent("a")
                    self.assertIsNotNone(link)
                    self.assertEqual(link["href"], src)
            for group in page.select("div.figure-legend"):
                with self.subTest(route=route, group_id=group.get("id")):
                    self.assertEqual(len(group.select("figure.hmm-figure")), 1)
                    self.assertEqual(len(group.select("ol.callout-legend")), 1)

    def test_overview_blocks_lead_the_page_at_full_width(self) -> None:
        for path in self.parts:
            page = self.pages[f"/parts/{path.stem}"]
            with self.subTest(mt=path.stem):
                header = page.select_one(".mt-header")
                if load_model_spec(path.stem) is None:
                    self.assertIsNone(page.select_one("figure.mt-model"))
                else:
                    model = header.select_one(":scope > figure.mt-model")
                    self.assertIsNotNone(model)
                    self.assertIsNotNone(model.select_one("a[href^='/models?mt=']"))
                triage = page.select_one("#start-here")
                if triage is not None:
                    self.assertIs(triage.parent, header)
                # Specifications and source documents follow the header at full width, then the manual.
                following = [
                    block.get("id") or " ".join(block["class"])
                    for block in header.find_next_siblings()
                ]
                expected = [
                    anchor
                    for anchor in ("specifications", "documents")
                    if page.find(id=anchor)
                ]
                if page.select_one(".doc-manual"):
                    expected.append("mt-doc")
                self.assertEqual(following, expected)

    def test_psref_sheets_open_from_compact_links(self) -> None:
        for path in self.parts:
            page = self.pages[f"/parts/{path.stem}"]
            sheets = page.select("#documents a[data-sheet]")
            with self.subTest(mt=path.stem):
                self.assertEqual(bool(sheets), bool(SOURCES[path.stem].psref))
                self.assertIsNone(
                    page.select_one("#specifications details.psref-sheet")
                )
                for link in sheets:
                    # The link opens the sheet itself; reference.js shows it in its popover instead.
                    popover = page.find(id=link["data-sheet"])
                    self.assertTrue(popover.has_attr("popover"))
                    self.assertEqual(popover.img["src"], link["href"])
                    close = popover.select_one(
                        f'button[popovertarget="{link["data-sheet"]}"]'
                    )
                    self.assertEqual(close.get("popovertargetaction"), "hide")
                    self.assertIsNotNone(popover.select_one('a[href^="/static/pdf/"]'))

    def test_no_page_or_model_data_names_macdat(self) -> None:
        # The specification survey is a build input only; the site never names it.
        served = {
            route: response.get_data(as_text=True)
            for route, response in self.responses.items()
        }
        for machine in MACHINES:
            if load_model_spec(machine.mt):
                route = f"/api/models/{machine.mt}.json"
                served[route] = self.client.get(route).get_data(as_text=True)
        for route, body in served.items():
            with self.subTest(route=route):
                self.assertNotIn("macdat", body.lower())

    def test_fru_search_links_exact_and_shared_part_occurrences(self) -> None:
        first = self.pages["/parts/8543"].select_one('a.fru[href="/fru?q=95F4878"]')
        self.assertIsNotNone(first)
        self.assertEqual(first.get_text(strip=True), "95F4878")

        with Path(FRU_INDEX_PATH).open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        by_number = {}
        for row in rows:
            by_number.setdefault(row["number"], []).append(row)
        unique_number = next(
            number
            for number, matches in by_number.items()
            if len({(row["machine"], row["section"]) for row in matches}) == 1
        )
        shared_number = next(
            number
            for number, matches in by_number.items()
            if len({row["machine"] for row in matches}) == 2
            and len({(row["machine"], row["section"]) for row in matches}) == 2
        )
        unique_rows = by_number[unique_number]
        shared_rows = by_number[shared_number]
        self.assertEqual(
            len({(row["machine"], row["section"]) for row in unique_rows}), 1
        )
        self.assertEqual(len({row["machine"] for row in shared_rows}), 2)
        self.assertEqual(
            len({(row["machine"], row["section"]) for row in shared_rows}), 2
        )

        def search(query):
            response = self.client.get("/fru", query_string={"q": query})
            self.assertEqual(response.status_code, 200)
            result = BeautifulSoup(response.data, "html.parser")
            return {
                link["href"]
                for link in result.select("section.doc-section a[href^='/parts/']")
            }

        unique_query = f"{unique_number[:3].lower()}-{unique_number[3:].lower()}"
        cases = (
            (
                unique_query,
                {f'/parts/{row["machine"]}#{row["section"]}' for row in unique_rows},
            ),
            (
                shared_number,
                {f'/parts/{row["machine"]}#{row["section"]}' for row in shared_rows},
            ),
        )
        for query, targets in cases:
            with self.subTest(query=query):
                self.assertEqual(search(query), targets)

        no_result_query = "N33 standby battery"
        if search(no_result_query):
            no_result_query = "zz-no-such-fru-2026"
        with self.subTest(query=no_result_query):
            self.assertEqual(search(no_result_query), set())

        self.assertEqual(len(self.pages["/fru"].select("section.doc-section")), 50)
        self.assertIsNotNone(self.pages["/fru"].select_one('a[href*="page=2"]'))

    def test_fru_csv_references_live_parts_and_numbers(self) -> None:
        with Path(FRU_INDEX_PATH).open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            with self.subTest(
                number=row["number"], machine=row["machine"], section=row["section"]
            ):
                page = self.pages[f'/parts/{row["machine"]}']
                section = page.find(id=row["section"])
                self.assertIsNotNone(section)
                self.assertTrue(
                    any(
                        link.get_text(strip=True) == row["number"]
                        for link in section.select("a.fru")
                    )
                )

    def test_error_pages_are_not_indexed_or_reference_enhanced(self) -> None:
        for route in ERROR_ROUTES:
            with self.subTest(route=route):
                page = self.pages[route]
                robots = page.find("meta", attrs={"name": "robots"})
                self.assertIsNotNone(robots)
                self.assertIn("noindex", robots["content"])
                self.assertIsNone(page.select_one('script[src*="/reference.js"]'))
                self.assertIsNone(page.find("link", rel="canonical"))

    def test_main_pages_use_external_styles_and_scripts(self) -> None:
        for route in (*PUBLIC_ROUTES, ERROR_ROUTES[0]):
            with self.subTest(route=route):
                page = self.pages[route]
                self.assertIsNone(page.find("style"))
                self.assertEqual(page.select("[style]"), [])
                for script in page.find_all("script"):
                    if script.get("type") == "application/ld+json":
                        data = json.loads(script.string)
                        self.assertEqual(data["@context"], "https://schema.org")
                        continue
                    self.assertTrue(
                        script.get("src") or script.get("type") == "importmap"
                    )

    def test_text_filters(self) -> None:
        nbsp = "\u00a0"
        self.assertEqual(
            keep_units_together("a 20 MHz 386SX under 8 lb"),
            f"a 20{nbsp}MHz 386SX under 8{nbsp}lb",
        )
        self.assertEqual(format_file_size(124274), f"121{nbsp}KB")
        self.assertEqual(format_file_size(1057862), f"1.0{nbsp}MB")
        self.assertEqual(format_file_size(None), "")
        self.assertIsNone(re.search(r"\d MHz", self.pages["/"].get_text()))

    def test_health_endpoint_is_exempt_from_canonical_host_redirect(self) -> None:
        for base_url in (
            "http://localhost",
            "https://oldthinkpad.com",
            "https://www.oldthinkpad.com",
            "https://oldthinkpad.appspot.com",
        ):
            with self.subTest(base_url=base_url):
                response = self.client.get("/health", base_url=base_url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_data(as_text=True), "ok")
                self.assertEqual(response.mimetype, "text/plain")

    def test_security_headers_and_csp_cover_importmaps(self) -> None:
        for route in (*PUBLIC_ROUTES, "/parts/2630", "/health", ERROR_ROUTES[0]):
            with self.subTest(route=route):
                response = self.responses.get(route) or self.client.get(route)
                csp = response.headers.get("Content-Security-Policy", "")
                self.assertIn("default-src 'self'", csp)
                self.assertIn("style-src 'self'", csp)
                self.assertIn("img-src 'self' data:", csp)
                self.assertIn("font-src 'self'", csp)
                self.assertIn("connect-src 'self'", csp)
                self.assertIn("object-src 'none'", csp)
                self.assertIn("base-uri 'self'", csp)
                self.assertIn("form-action 'self'", csp)
                self.assertIn("frame-ancestors 'self'", csp)
                self.assertNotIn("'unsafe-inline'", csp)
                self.assertNotIn("'unsafe-eval'", csp)

        # Every rendered importmap script must match a SHA-256 hash in script-src.
        for route in ("/", "/models", "/parts/2630"):
            with self.subTest(importmap_route=route):
                csp = self.responses[route].headers["Content-Security-Policy"]
                importmaps = self.pages[route].select('script[type="importmap"]')
                self.assertEqual(len(importmaps), 1)
                digest = base64.b64encode(
                    hashlib.sha256(
                        (importmaps[0].string or "").encode("utf-8")
                    ).digest()
                ).decode("ascii")
                self.assertIn(f"'sha256-{digest}'", csp)

        # Raw PDFs omit CSP in local dev so browser PDF viewers are not blocked.
        pdf_response = self.client.head("/static/pdf/vol4hmm.pdf")
        self.assertEqual(pdf_response.status_code, 200)
        self.assertNotIn("Content-Security-Policy", pdf_response.headers)

    def test_custom_500_error_page(self) -> None:
        prev_testing = app.testing
        prev_propagate = app.config.get("PROPAGATE_EXCEPTIONS")
        app.testing = False
        app.config["PROPAGATE_EXCEPTIONS"] = False
        try:
            with mock.patch(
                "web.main.load_library_documents", side_effect=RuntimeError("boom")
            ):
                response = app.test_client().get("/library")
        finally:
            app.testing = prev_testing
            app.config["PROPAGATE_EXCEPTIONS"] = prev_propagate

        self.assertEqual(response.status_code, 500)
        self.assertIn("Content-Security-Policy", response.headers)
        body = response.get_data(as_text=True)
        self.assertNotIn("macdat", body.lower())
        page = BeautifulSoup(body, "html.parser")
        self.assertEqual(len(page.find_all("main")), 1)
        self.assertEqual(len(page.find_all("h1")), 1)
        self.assertIn("Error 500", page.get_text())
        self.assertIsNone(page.find("link", rel="canonical"))
        self.assertIsNone(page.select_one('script[src*="/reference.js"]'))
        self.assertIsNone(page.find("style"))
        self.assertEqual(page.select("[style]"), [])
        robots = page.find("meta", attrs={"name": "robots"})
        self.assertIsNotNone(robots)
        self.assertIn("noindex", robots["content"])
        ids = Counter(tag["id"] for tag in page.select("[id]"))
        self.assertEqual([name for name, count in ids.items() if count > 1], [])

    def test_app_yaml_sets_scaling_cap(self) -> None:
        config = yaml.safe_load((WEB_DIR / "app.yaml").read_text(encoding="utf-8"))
        self.assertEqual(config["automatic_scaling"]["max_instances"], 2)
        self.assertEqual(config["default_expiration"], "30d")
        self.assertIn("--workers 1 --threads 8 --timeout 0", config["entrypoint"])
        handlers = config["handlers"]
        static_handlers = [
            h for h in handlers if "static_files" in h or "static_dir" in h
        ]
        self.assertTrue(static_handlers)
        for handler in static_handlers:
            with self.subTest(url=handler["url"]):
                headers = handler.get("http_headers", {})
                self.assertEqual(
                    headers.get("Strict-Transport-Security"),
                    "max-age=31536000; includeSubDomains",
                )
        urls = [h["url"] for h in handlers]
        self.assertIn(r"/favicon\.ico", urls)
        parts_idx = urls.index("/static/images/parts")
        static_idx = urls.index("/static")
        self.assertLess(parts_idx, static_idx)
        self.assertEqual(
            handlers[parts_idx]["http_headers"].get("X-Robots-Tag"), "noindex"
        )

    def test_top_level_trailing_slashes_redirect(self) -> None:
        for path in ("/library", "/fru", "/error-codes", "/models", "/about"):
            with self.subTest(path=path):
                response = self.client.get(f"{path}/")
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response.headers["Location"], path)
        response = self.client.get("/fru/?q=95F4878")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.headers["Location"], "/fru?q=95F4878")

    def test_models_noindex_with_mt_query(self) -> None:
        self.assertIsNone(self.pages["/models"].find("meta", attrs={"name": "robots"}))
        filtered = BeautifulSoup(self.client.get("/models?mt=2630").data, "html.parser")
        robots = filtered.find("meta", attrs={"name": "robots"})
        self.assertIsNotNone(robots)
        self.assertEqual(robots["content"], "noindex, follow")

    def test_pagination_links_omit_empty_params_and_page_one(self) -> None:
        fru_next = self.pages["/fru"].select_one(
            'nav[aria-label="FRU results pages"] a'
        )
        self.assertEqual(fru_next["href"], "/fru?page=2")
        fru_p2 = BeautifulSoup(self.client.get("/fru?page=2").data, "html.parser")
        fru_prev = fru_p2.select_one('nav[aria-label="FRU results pages"] a')
        self.assertEqual(fru_prev["href"], "/fru")

        err_next = self.pages["/error-codes"].select_one(
            'nav[aria-label="Error code result pages"] a'
        )
        self.assertEqual(err_next["href"], "/error-codes?page=2")
        err_p2 = BeautifulSoup(
            self.client.get("/error-codes?page=2").data, "html.parser"
        )
        err_prev = err_p2.select_one('nav[aria-label="Error code result pages"] a')
        self.assertEqual(err_prev["href"], "/error-codes")

    def test_cache_control_and_etag_headers(self) -> None:
        for route, expected_cc in (
            ("/", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/library", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/about", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/models", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/parts/2630", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/robots.txt", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/sitemap.xml", "public, max-age=3600, stale-while-revalidate=86400"),
            ("/api/models/2630.json", "public, max-age=86400"),
            ("/fru", "public, max-age=300"),
            ("/error-codes", "public, max-age=300"),
        ):
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers.get("Cache-Control"), expected_cc)
                etag = response.headers.get("ETag")
                self.assertTrue(etag)
                conditional = self.client.get(route, headers={"If-None-Match": etag})
                self.assertEqual(conditional.status_code, 304)
        health = self.client.get("/health")
        self.assertEqual(health.headers.get("Cache-Control"), "no-store")

    def test_library_and_about_structured_data(self) -> None:
        lib_scripts = self.pages["/library"].select(
            'script[type="application/ld+json"]'
        )
        self.assertEqual(len(lib_scripts), 1)
        lib_nodes = {
            node["@type"]: node for node in json.loads(lib_scripts[0].string)["@graph"]
        }
        self.assertIn("CollectionPage", lib_nodes)
        self.assertIn("BreadcrumbList", lib_nodes)
        self.assertEqual(
            [item["name"] for item in lib_nodes["BreadcrumbList"]["itemListElement"]],
            ["Home", "Document library"],
        )

        about_scripts = self.pages["/about"].select(
            'script[type="application/ld+json"]'
        )
        self.assertEqual(len(about_scripts), 1)
        about_data = json.loads(about_scripts[0].string)
        self.assertEqual(about_data["@type"], "BreadcrumbList")
        self.assertEqual(
            [item["name"] for item in about_data["itemListElement"]],
            ["Home", "About"],
        )

    def test_hero_posters_set_high_fetchpriority(self) -> None:
        hero_img = self.pages["/"].select_one(".home-hero-art img")
        self.assertEqual(hero_img.get("fetchpriority"), "high")
        self.assertIsNone(hero_img.get("decoding"))
        workbench_img = self.pages["/models"].select_one("#viewer-placeholder img")
        self.assertEqual(workbench_img.get("fetchpriority"), "high")
        self.assertIsNone(workbench_img.get("decoding"))


if __name__ == "__main__":
    unittest.main()
