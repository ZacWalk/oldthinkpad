"""Publish catalogue portraits from the workbench geometry using a local headless Chromium."""

import argparse
import base64
from functools import partial
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "web" / "static" / "js"
MODELS = ROOT / "web" / "data" / "models"
OUT = ROOT / "web" / "static" / "images" / "models"


def publish_figure(spec: dict) -> None:
    # The reconciliation tools edit the entire service document as one raw block.
    # Bake the figure after the machine name and type without touching service illustrations.
    from flask import render_template
    from web.main import app

    path = ROOT / "web" / "templates" / "parts" / f"{spec['mt']}.html"
    header = '<header class="mt-header">'
    with app.test_request_context():
        figure = render_template("_parts_model.html", model=spec).strip()
    with path.open(encoding="utf-8", newline="") as f:
        source = f.read()
    if source.count(header) != 1:
        raise ValueError(f"{path}: expected one machine header")
    nl = "\r\n" if "\r\n" in source else "\n"
    lines = (nl + "          ").join(line.strip() for line in figure.splitlines() if line.strip())
    start = source.index(header) + len(header)
    end = source.index("</header>", start)
    intro = source[start:end]
    intro = re.sub(r'\s*<figure class="mt-model">.*?</figure>', "", intro, count=1, flags=re.S)
    intro = re.sub(r'\s*<img class="mt-header-image"[^>]*>', "", intro, count=1)
    intro, count = re.subn(r'(<p class="mt-sub">.*?</p>)', lambda m: m[1] + nl + "          " + lines,
                           intro, count=1, flags=re.S)
    if count != 1:
        raise ValueError(f"{path}: missing machine type in header")
    updated = source[:start] + intro + source[end:]
    if updated != source:
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(updated)


def browser_path() -> str:
    candidates = [os.getenv("CHROME_BIN"), *(shutil.which(name) for name in
                  ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome")),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise SystemExit("Set CHROME_BIN to a local Chromium, Chrome or Edge executable.")


def image_bytes(uri: str, subtype: str) -> bytes:
    prefix = f"data:image/{subtype};base64,"
    if not uri.startswith(prefix):
        raise ValueError(f"Chromium did not return a {subtype} image.")
    return base64.b64decode(uri[len(prefix):], validate=True)


class StudioHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, page: bytes, **kwargs):
        self.page = page
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        if self.path == "/":
            body, mime = self.page, "text/html; charset=utf-8"
        elif self.path == "/model_checks.js":
            body, mime = Path(__file__).with_name("model_checks.js").read_bytes(), "text/javascript"
        elif re.fullmatch(r"/js/(model|vendor)/[\w.-]+\.js", self.path):
            path = JS / self.path.removeprefix("/js/")
            if not path.is_file():
                self.send_error(404)
                return
            body, mime = path.read_bytes(), "text/javascript"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args) -> None:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mt", nargs="*", help="four-digit reference codes (default: all)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="render and check every configuration without writing images")
    mode.add_argument("--cutout", type=Path, metavar="OUTPUT.png",
                      help="write one transparent 1600 x 1200 PNG instead of publishing catalogue images")
    mode.add_argument("--brand", action="store_true", help="render the 701C brand master, transparent web sizes and social preview")
    args = parser.parse_args()
    if args.brand:
        if args.mt:
            parser.error("--brand always renders the 701C; do not supply a machine type")
        args.mt = ["2630"]
    if args.cutout and (len(args.mt) != 1 or args.cutout.suffix.lower() != ".png"):
        parser.error("--cutout requires one machine type and a .png output path")
    paths = sorted(MODELS.glob("[0-9][0-9][0-9][0-9].json"))
    if missing := set(args.mt) - {p.stem for p in paths}:
        parser.error(f"Unknown machine type(s): {', '.join(sorted(missing))}")
    specs = [json.loads(p.read_text(encoding="utf-8")) for p in paths if not args.mt or p.stem in args.mt]
    job = json.dumps({"specs": specs, "check": args.check, "cutout": bool(args.cutout or args.brand),
                      "brand": args.brand}).replace("<", "\\u003c")
    template = Path(__file__).with_name("model_studio.html").read_text(encoding="utf-8")
    handler = partial(StudioHandler, page=template.replace("__JOB__", job).encode("utf-8"))
    executable = browser_path()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, tempfile.TemporaryDirectory() as profile:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run = subprocess.run(
                [executable, "--headless", "--no-first-run", "--disable-background-networking",
                 "--use-angle=swiftshader", "--enable-unsafe-swiftshader", f"--user-data-dir={profile}",
                 "--dump-dom", f"http://127.0.0.1:{server.server_port}/"],
                capture_output=True, timeout=480, check=True,
            )
        finally:
            server.shutdown()
            thread.join()
    match = re.search(r'<pre id="result">([^<]+)</pre>', run.stdout.decode("utf-8"))
    if not match:
        raise SystemExit("Chromium did not complete the render:\n" + run.stderr.decode("utf-8", errors="replace")[-1800:])
    report = json.loads(unescape(match[1]))
    if "error" in report:
        raise SystemExit(report["error"])
    results = report["results"]
    expected = [(s["mt"], c["id"]) for s in specs for c in (s["configurations"] if args.check else s["configurations"][:1])]
    if [(r["mt"], r["variant"]) for r in results] != expected:
        raise SystemExit("Incomplete set of rendered configurations.")
    if args.check:
        print(f"Rendered and checked {len(results)} configurations across {len(specs)} machine references.")
        return
    if args.cutout or args.brand:
        home = OUT.parent / "home"
        master = args.cutout or home / "thinkpad-701c-cutout.png"
        outputs = {master: image_bytes(results[0]["cutout"], "png")}
        if args.brand:
            art = results[0]["brand"]
            outputs.update({home / f"thinkpad-701c-{size}.webp": image_bytes(art[str(size)], "webp")
                            for size in (96, 320, 640)})
            outputs[OUT.parent / "og-701c.jpg"] = image_bytes(art["social"], "jpeg")
        for dest, image in outputs.items():
            dest.write_bytes(image)
        print(f"Wrote {len(outputs)} portrait asset(s); transparent master: {master}.")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    for result in results:
        for width in ("360", "720"):
            image = image_bytes(result["images"][width], "webp")
            (OUT / f"{result['mt']}-{width}.webp").write_bytes(image)
    for spec in specs:
        publish_figure(spec)
    print(f"Published {len(results)} parts-page figures and {len(results) * 2} WebP renders to {OUT}.")


if __name__ == "__main__":
    main()
