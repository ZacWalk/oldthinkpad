"""Generate the machine service references.

    python -m tools.partsgen            # every machine, lookups and drawings
    python -m tools.partsgen 2630 2610  # just these pages (lookups untouched)

Reads golden.csv, web/data/models/*.json, web/data/library_documents.json and
the PDFs in web/static/pdf/. Writes web/templates/parts/<mt>.html, the SVG
drawings under web/static/images/parts/ and, on a full run, the lookup
indexes web/data/fru_index.csv and web/data/post_codes.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from . import lookups, specs
from .manual import build_part
from .page import page
from .render import ART_DIR, Art, write_text_atomic
from .sources import SOURCES

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
PARTS_DIR = WEB / "templates" / "parts"
DATA = WEB / "data"


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    rows = sorted(
        {tuple(r[c] for c in columns): r for r in rows}.values(),
        key=lambda r: tuple(str(r[c]) for c in columns),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _stage_parent(parts_dir: Path, art_dir: Path, data_dir: Path) -> Path:
    """Return a parent directory on the same filesystem as the target outputs."""
    parts_dir.parent.mkdir(parents=True, exist_ok=True)
    art_dir.parent.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        common = Path(os.path.commonpath([parts_dir.parent, art_dir.parent, data_dir]))
    except ValueError:
        return parts_dir.parent
    return common if common.is_dir() else parts_dir.parent


def _publish_full(
    stage_root: Path,
    stage_parts: Path,
    stage_art: Path,
    stage_data: Path,
    parts_dir: Path,
    art_dir: Path,
    data_dir: Path,
) -> None:
    """Swap staged full-build outputs into place, rolling back on any error."""
    backup_root = stage_root / "backup"
    backup_root.mkdir(parents=True, exist_ok=True)
    swapped_dirs: list[tuple[Path, Path | None]] = []
    swapped_files: list[tuple[Path, Path | None]] = []

    dir_swaps = (
        (stage_art, art_dir, backup_root / "art"),
        (stage_parts, parts_dir, backup_root / "parts"),
    )
    file_swaps = (
        (
            stage_data / "fru_index.csv",
            data_dir / "fru_index.csv",
            backup_root / "fru_index.csv",
        ),
        (
            stage_data / "post_codes.csv",
            data_dir / "post_codes.csv",
            backup_root / "post_codes.csv",
        ),
    )

    try:
        for src, dst, backup in dir_swaps:
            dst.parent.mkdir(parents=True, exist_ok=True)
            had_dst = dst.exists()
            if had_dst:
                os.replace(dst, backup)
            try:
                os.replace(src, dst)
            except BaseException:
                if had_dst and backup.exists() and not dst.exists():
                    os.replace(backup, dst)
                raise
            swapped_dirs.append((dst, backup if had_dst else None))

        for src, dst, backup in file_swaps:
            dst.parent.mkdir(parents=True, exist_ok=True)
            had_dst = dst.exists()
            if had_dst:
                shutil.copy2(dst, backup)
            os.replace(src, dst)
            swapped_files.append((dst, backup if had_dst else None))
    except BaseException:
        for dst, backup in reversed(swapped_files):
            if backup is not None and backup.exists():
                os.replace(backup, dst)
            else:
                dst.unlink(missing_ok=True)
        for idx, (dst, backup) in enumerate(reversed(swapped_dirs)):
            if dst.exists():
                os.replace(dst, stage_root / f"rollback-{idx}")
            if backup is not None and backup.exists():
                os.replace(backup, dst)
        raise


def _publish_partial(
    stage_root: Path,
    stage_parts: Path,
    stage_art: Path,
    wanted: list[str],
    art_keys: list[str],
    parts_dir: Path,
    art_dir: Path,
) -> None:
    """Atomically replace only the files produced by a partial build, rolling back on error."""
    backup_root = stage_root / "backup"
    swapped_files: list[tuple[Path, Path | None]] = []
    pairs = [
        (stage_art / key, art_dir / key, backup_root / "art" / key) for key in art_keys
    ] + [
        (
            stage_parts / f"{mt}.html",
            parts_dir / f"{mt}.html",
            backup_root / "parts" / f"{mt}.html",
        )
        for mt in wanted
    ]

    try:
        for src, dst, backup in pairs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            had_dst = dst.exists()
            if had_dst:
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup)
            os.replace(src, dst)
            swapped_files.append((dst, backup if had_dst else None))
    except BaseException:
        for dst, backup in reversed(swapped_files):
            if backup is not None and backup.exists():
                os.replace(backup, dst)
            else:
                dst.unlink(missing_ok=True)
        raise


def build(
    wanted: list[str],
    *,
    full: bool,
    catalogue: dict,
    families: dict[str, str],
    library: list[dict],
    load_model_spec,
    sources_map: dict = SOURCES,
    parts_dir: Path = PARTS_DIR,
    art_dir: Path = ART_DIR,
    data_dir: Path = DATA,
) -> None:
    """Generate machine references into a same-filesystem staging dir, then publish atomically."""
    stage_parent = _stage_parent(parts_dir, art_dir, data_dir)
    stage_root = Path(tempfile.mkdtemp(prefix=".partsgen-stage-", dir=stage_parent))
    try:
        stage_parts = stage_root / "parts"
        stage_art = stage_root / "art"
        stage_data = stage_root / "data"
        stage_parts.mkdir(parents=True, exist_ok=True)
        stage_art.mkdir(parents=True, exist_ok=True)

        art = Art(out_dir=stage_art)
        fru, post = [], []
        for mt in wanted:
            started = time.time()
            machine = catalogue[mt]
            sources = sources_map[mt]
            types = machine.types or (mt,)
            parts = [build_part(part) for part in sources.parts]
            html = page(
                machine,
                families[machine.family],
                load_model_spec(mt),
                specs.load(types),
                sources,
                parts,
                library,
                art,
            )
            write_text_atomic(stage_parts / f"{mt}.html", html)
            fru += lookups.fru_rows(mt, parts)
            post += lookups.post_rows(mt, parts)
            sections = sum(1 for part in parts for _ in part.walk())
            print(
                f"{mt} {machine.name}: {sections} sections, {len(html) // 1024} KB "
                f"({time.time() - started:.1f}s)"
            )

        if full:
            stage_data.mkdir(parents=True, exist_ok=True)
            _write_csv(stage_data / "fru_index.csv", lookups.FRU_COLUMNS, fru)
            _write_csv(stage_data / "post_codes.csv", lookups.POST_COLUMNS, post)
            _publish_full(
                stage_root,
                stage_parts,
                stage_art,
                stage_data,
                parts_dir,
                art_dir,
                data_dir,
            )
            print(
                f"{len(art.written)} drawings, {len(fru)} FRU listings, {len(post)} error-code entries"
            )
        else:
            _publish_partial(
                stage_root,
                stage_parts,
                stage_art,
                wanted,
                list(art.written),
                parts_dir,
                art_dir,
            )
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "machines", nargs="*", help="machine types to build (default: all)"
    )
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    from web.main import MACHINE_FAMILIES, MACHINES, load_model_spec  # noqa: E402

    families = {key: title for key, title, _ in MACHINE_FAMILIES}
    catalogue = {m.mt: m for m in MACHINES}
    library = json.loads((DATA / "library_documents.json").read_text(encoding="utf-8"))[
        "documents"
    ]
    wanted = args.machines or list(catalogue)
    unknown = [mt for mt in wanted if mt not in catalogue or mt not in SOURCES]
    if unknown:
        print(
            f"no catalogue entry or sources for: {', '.join(unknown)}", file=sys.stderr
        )
        return 2
    build(
        wanted,
        full=not args.machines,
        catalogue=catalogue,
        families=families,
        library=library,
        load_model_spec=load_model_spec,
        sources_map=SOURCES,
        parts_dir=PARTS_DIR,
        art_dir=ART_DIR,
        data_dir=DATA,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
