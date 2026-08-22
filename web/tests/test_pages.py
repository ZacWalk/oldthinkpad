"""Rendered-page regression checks. Run from the repository root with unittest."""

from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Doctype
import yaml

from tools.reconcile_parts import intro, restructure, specs
from tools.reconcile_parts.verify import check_file
from web.main import (LIBRARY_CATEGORIES, LIBRARY_DOCS_PATH, MACHINES, PDF_DIR, app,
                      format_file_size, keep_units_together, load_library_documents, load_model_spec)


WEB_DIR = Path(app.root_path)
PARTS_DIR = WEB_DIR / "templates" / "parts"
PUBLIC_ROUTES = ("/", "/about", "/library", "/models")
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
        expected = {"base.html", "index.html", "about.html", "library.html",
                    "models.html", "404.html", "_site_cards.html", "_site_menu.html", "_model_image.html", "_parts_model.html"}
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
                self.assertEqual(self.responses[route].status_code,
                                 404 if route in ERROR_ROUTES else 200)
                self.assertTrue(any(isinstance(node, Doctype) for node in page.contents))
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
            "/models": "Experimental ThinkPad 3D Models | OldThinkPad",
            "/about": "About the Vintage ThinkPad Archive | OldThinkPad",
        }
        for route, title in expected.items():
            with self.subTest(route=route):
                page = self.pages[route]
                self.assertEqual(page.title.get_text(strip=True), title)
                self.assertEqual(page.find("meta", property="og:title")["content"],
                                 title)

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
                for attribute in ("aria-controls", "aria-labelledby", "aria-describedby"):
                    for element in page.find_all(attrs={attribute: True}):
                        for target in element[attribute].split():
                            self.assertIn(target, ids, f"{route}: {attribute}={target}")

    def test_local_links_and_assets(self) -> None:
        checked_routes = {}
        for route, page in self.pages.items():
            for element in page.select("a[href], img[src], script[src], link[rel=stylesheet]"):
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
                    expected = 404 if target_path == route and route in ERROR_ROUTES else 200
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
                    self.assertTrue(image.has_attr("alt"), f"{route}: {image.get('src')}")
                for control in page.select("input:not([type=hidden]), select, textarea"):
                    control_id = control.get("id")
                    label = page.find("label", attrs={"for": control_id}) if control_id else None
                    self.assertTrue(
                        label or control.find_parent("label") or control.get("aria-label")
                        or control.get("aria-labelledby"),
                        f"{route}: unlabeled {control.name} {control_id}",
                    )
                for button in page.find_all("button"):
                    self.assertIn(button.get("type"), ("button", "submit", "reset"))
                    self.assertTrue(button.get_text(strip=True) or button.get("aria-label"))
                for link in page.select('a[target="_blank"]'):
                    self.assertIn("noopener", link.get("rel", []))

    def test_primary_navigation_current_page(self) -> None:
        for route in PUBLIC_ROUTES:
            with self.subTest(route=route):
                current = self.pages[route].select('.main-nav details[data-site-menu] a[aria-current="page"]')
                self.assertEqual(len(current), 1)
                self.assertEqual(current[0]["href"], route)

    def test_catalogue_links_to_every_machine_once(self) -> None:
        links = [link["href"] for link in self.pages["/"].select('#machine-catalog a[href^="/parts/"]')]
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
                self.assertEqual(links[0].find_parent("h4"), card.select_one("h4.machine-card-title"))
                for image in card.find_all("img"):
                    self.assertEqual(image["alt"], "")

    def test_catalogue_matches_the_reference_pages(self) -> None:
        self.assertCountEqual([machine.mt for machine in MACHINES],
                              [path.stem for path in self.parts])
        cards = {link["href"]: link.get_text(strip=True)
                 for link in self.pages["/"].select("a.machine-card-link")}
        for machine in MACHINES:
            with self.subTest(mt=machine.mt):
                heading = self.pages[machine.url].find("h1").get_text(" ", strip=True)
                self.assertEqual(" ".join(heading.split()), machine.name)
                self.assertEqual(cards[machine.url], machine.name)
                self.assertRegex(machine.years, r"^(199\d)(–\d\d)?$")

    def test_card_and_parts_header_show_the_named_workbench_model(self) -> None:
        cards = {card.select_one(".machine-card-link")["href"]: card for card in self.pages["/"].select(".machine-card")}
        for machine in MACHINES:
            with self.subTest(mt=machine.mt):
                label = load_model_spec(machine.mt)["configurations"][0]["label"]
                card = cards[machine.url].select_one("figure")
                header = self.pages[machine.url].select_one(".mt-header figure.mt-model")
                self.assertEqual(" ".join(card.figcaption.stripped_strings).replace("\u00a0", " "), label)
                self.assertIn(label, header.figcaption.get_text(" ", strip=True))
                self.assertIn("3D reconstruction", header.figcaption.get_text())
                self.assertEqual(header.select_one(".mt-turntable")["data-mt"], machine.mt)
                self.assertIsNotNone(header.select_one(".mt-orbit-tools[hidden]"))
                self.assertEqual(bool(header.select_one('[data-view="fold"]')), machine.mt == "2630")
                self.assertIsNone(self.pages[machine.url].select_one(".mt-header img:not(.model-render)"))
                self.assertIsNotNone(self.pages[machine.url].select_one('script[type="module"][src$="/inline.js"]'))
                link = urlsplit(header.a["href"])
                self.assertEqual((link.path, parse_qs(link.query)), ("/models", {"mt": [machine.mt]}))
                for figure in (card, header):
                    image = figure.img
                    prefix = f"/static/images/models/{machine.mt}-"
                    self.assertEqual(image["src"], f"{prefix}360.webp")
                    self.assertEqual([entry.strip() for entry in image["srcset"].split(",")],
                                     [f"{prefix}{w}.webp {w}w" for w in (360, 720)])
                for w in (360, 720):
                    path = WEB_DIR / "static" / "images" / "models" / f"{machine.mt}-{w}.webp"
                    with path.open("rb") as image_file:
                        self.assertEqual(image_file.read(12)[8:], b"WEBP")

    def test_brand_art_links_to_the_butterfly_and_keeps_real_alpha(self) -> None:
        hero = self.pages["/"].select_one(".home-hero-art")
        self.assertEqual(hero["href"].rstrip("/"), "/parts/2630")
        for item in hero.img["srcset"].split(","):
            url, width = item.split()
            data = (WEB_DIR / url.lstrip("/")).read_bytes()
            self.assertTrue(url.endswith(f"-{width[:-1]}.webp"))
            self.assertEqual(data[8:16], b"WEBPVP8X")
            self.assertTrue(data[20] & 0x10, f"No alpha channel in {url}")

    def test_workbench_poster_matches_the_requested_family_without_javascript(self) -> None:
        for query, mt in (("", "2630"), ("?mt=2523", "2523"), ("?mt=2620&variant=360c", "2620"),
                          ("?mt=0000", "2630")):
            with self.subTest(query=query):
                page = BeautifulSoup(self.client.get(f"/models{query}").data, "html.parser")
                self.assertEqual(page.select_one("#machine option[selected]")["value"], mt)
                poster = page.select_one("#viewer-placeholder")
                self.assertTrue(poster.img["src"].endswith(f"/{mt}-360.webp"))
                self.assertIn(load_model_spec(mt)["configurations"][0]["label"], poster.get_text(" ", strip=True))
                self.assertEqual(poster.a["href"], f"/parts/{mt}")

    def test_main_page_images_reserve_their_space(self) -> None:
        for route in (*PUBLIC_ROUTES, ERROR_ROUTES[0]):
            for image in self.pages[route].find_all("img"):
                with self.subTest(route=route, src=image.get("src")):
                    self.assertTrue(image.get("width") and image.get("height"))
                    asset_path = unquote(urlsplit(image["src"]).path).lstrip("/")
                    self.assertTrue((WEB_DIR / asset_path).is_file())

    def test_library_retains_every_document(self) -> None:
        documents = load_library_documents()
        links = [link["href"] for link in self.pages["/library"].select(".library-doc h3 a")]
        self.assertCountEqual(links, [document["url"] for document in documents])
        self.assertIsNotNone(self.pages["/library"].select_one("#library-result-count"))
        self.assertIsNotNone(self.pages["/library"].select_one("#library-empty[hidden]"))

    def test_library_links_every_pdf_file(self) -> None:
        linked = {unquote(link["href"]) for link in self.pages["/library"].select("a[href]")}
        for pdf in Path(PDF_DIR).glob("*.pdf"):
            with self.subTest(pdf=pdf.name):
                self.assertIn(f"/static/pdf/{pdf.name}", linked)

    def test_library_metadata_is_complete(self) -> None:
        entries = json.loads(Path(LIBRARY_DOCS_PATH).read_text(encoding="utf-8"))["documents"]
        names = [entry["filename"] for entry in entries]
        self.assertEqual([name for name, count in Counter(names).items() if count > 1], [])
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
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        root = ElementTree.fromstring(response.data)
        paths = [urlsplit(loc.text).path for loc in root.findall("s:url/s:loc", namespace)]
        self.assertEqual([path for path, count in Counter(paths).items() if count > 1], [])
        expected = {*PUBLIC_ROUTES, *(f"/parts/{path.stem}" for path in self.parts),
                    *(document["url"] for document in load_library_documents())}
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
        response = self.client.get("/library?q=700", base_url="https://www.oldthinkpad.com")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.headers["Location"], "https://oldthinkpad.com/library?q=700")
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
                self.assertEqual(check_file(path), [])
                self.assertIsNotNone(page.select_one(".breadcrumbs"))
                self.assertIsNotNone(page.select_one(".mt-reference-note"))
                self.assertIsNotNone(page.select_one(".mt-toc-nav"))
                self.assertIsNotNone(page.select_one(".mt-toc-side details:not([open]) > summary"))
                self.assertIsNotNone(page.select_one(".mt-toc-side details > .mt-toc-nav"))
                self.assertIsNotNone(page.select_one('details[data-site-menu]:not([open]) > summary'))
                self.assertEqual(page.select_one(".mt-toc-heading").name, "h2")
                self.assertEqual(page.select_one(".mt-triage-heading").name, "h2")
                self.assertFalse(page.select_one(".mt-toc-nav").has_attr("hidden"))
                self.assertIsNotNone(page.select_one('script[src$="/reference.js"][defer]'))
                articles = page.select("article.doc-section[id]")
                links = page.select('.mt-toc-nav a[href^="#"]')
                self.assertCountEqual([link["href"][1:] for link in links],
                                      [article["id"] for article in articles])
                for table in page.select(".page-body table"):
                    self.assertIsNotNone(table.find_parent(class_="table-scroll"),
                                         f"{route}: table without a scroll container")

    def test_canonical_urls_for_reference_aliases(self) -> None:
        for path in self.parts:
            route = f"/parts/{path.stem}"
            with self.subTest(route=route):
                response = self.client.get(route + "/")
                self.assertEqual(response.status_code, 200)
                page = BeautifulSoup(response.data, "html.parser")
                canonical = page.find("link", rel="canonical")["href"]
                self.assertEqual(urlsplit(canonical).path, route)

    def test_error_pages_are_not_indexed_or_reference_enhanced(self) -> None:
        for route in ERROR_ROUTES:
            with self.subTest(route=route):
                page = self.pages[route]
                robots = page.find("meta", attrs={"name": "robots"})
                self.assertIsNotNone(robots)
                self.assertIn("noindex", robots["content"])
                self.assertIsNone(page.select_one('script[src$="/reference.js"]'))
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
                    self.assertTrue(script.get("src") or script.get("type") == "importmap")

    def test_text_filters(self) -> None:
        nbsp = "\u00a0"
        self.assertEqual(keep_units_together("a 20 MHz 386SX under 8 lb"),
                         f"a 20{nbsp}MHz 386SX under 8{nbsp}lb")
        self.assertEqual(format_file_size(124274), f"121{nbsp}KB")
        self.assertEqual(format_file_size(1057862), f"1.0{nbsp}MB")
        self.assertEqual(format_file_size(None), "")
        self.assertIsNone(re.search(r"\d MHz", self.pages["/"].get_text()))


class ReferenceVerifierTests(unittest.TestCase):
    def test_body_links_are_checked_in_the_current_document_wrapper(self) -> None:
        source = """{% block title %}Test reference{% endblock %}
{% raw %}
<nav class="mt-toc-nav"><a href="#overview">Overview</a></nav>
<div class="mt-doc">
  <article class="doc-section" id="overview">
    <h3 class="doc-section-title">Overview</h3>
    <p id="step-one">A procedure step.</p>
    <a href="#step-one">Existing step</a>
    <a href="#missing-step">Missing step</a>
  </article>
</div>
{% endraw %}"""
        with TemporaryDirectory(prefix="oldthinkpad-html-test-") as directory:
            path = Path(directory) / "test.html"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                check_file(path),
                ["test.html: E5 body link #missing-step has no matching element"],
            )

    def test_duplicate_group_ids_are_reported(self) -> None:
        source = """{% block title %}Test reference{% endblock %}
{% raw %}
<nav class="mt-toc-nav"><a href="#overview">Overview</a></nav>
<div class="mt-doc">
  <section id="group-overview">
    <article class="doc-section" id="overview">
      <h3 class="doc-section-title">Overview</h3>
    </article>
  </section>
  <section id="group-overview"></section>
</div>
{% endraw %}"""
        with TemporaryDirectory(prefix="oldthinkpad-html-test-") as directory:
            path = Path(directory) / "test.html"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                check_file(path),
                ["test.html: E11 duplicate element id #group-overview"],
            )


class OverviewGeneratorTests(unittest.TestCase):
    heading = '<h2 class="doc-content-heading">Service Reference</h2>\n'
    overview = '<article class="doc-section" id="product-overview">Overview</article>\n'
    retained = '<article class="doc-section" id="general-notes">Preserve this.</article>\n'

    def test_regeneration_preserves_other_sections_without_duplicate_groups(self) -> None:
        for old_content in ("", self.overview, self.overview + self.retained):
            with self.subTest(old_content=old_content), TemporaryDirectory(
                prefix="oldthinkpad-overview-test-"
            ) as directory:
                path = Path(directory) / "2603.html"
                path.write_text(
                    self.heading + specs.OVERVIEW_OPEN + "\n" + old_content
                    + "</section>\n" + specs.OVERVIEW_OPEN + "</section>\n",
                    encoding="utf-8",
                )
                with patch.object(specs, "PARTS_DIR", Path(directory)), patch.object(
                    specs, "build_section", return_value=self.overview.rstrip()
                ):
                    self.assertTrue(specs.apply_to("2603", []))
                    output = path.read_text(encoding="utf-8")
                    self.assertEqual(output.count('id="group-overview"'), 1)
                    self.assertEqual(output.count('id="product-overview"'), 1)
                    if self.retained in old_content:
                        self.assertIn(self.retained, output)
                    self.assertTrue(specs.apply_to("2603", []))
                    self.assertEqual(path.read_text(encoding="utf-8"), output)

    def test_ambiguous_groups_are_rejected_without_writing(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-overview-test-") as directory:
            path = Path(directory) / "2603.html"
            source = self.heading + (
                specs.OVERVIEW_OPEN + "\n" + self.retained + "</section>\n"
            ) * 2
            path.write_text(source, encoding="utf-8")
            with patch.object(specs, "PARTS_DIR", Path(directory)):
                with self.assertRaisesRegex(ValueError, "ambiguous overview groups"):
                    specs.apply_to("2603", [])
            self.assertEqual(path.read_text(encoding="utf-8"), source)


class ReferenceNavigationGeneratorTests(unittest.TestCase):
    def test_regenerated_navigation_retains_semantic_headings(self) -> None:
        page = intro.read_page(PARTS_DIR / "2603.html")
        fragments = (
            (intro.build_panel(page, ""), ".mt-triage-heading"),
            (restructure.build_toc([], ""), ".mt-toc-heading"),
        )
        for source, selector in fragments:
            with self.subTest(selector=selector):
                heading = BeautifulSoup(source, "html.parser").select_one(selector)
                self.assertIsNotNone(heading)
                self.assertEqual(heading.name, "h2")


if __name__ == "__main__":
    unittest.main()
