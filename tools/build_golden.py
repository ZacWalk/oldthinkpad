"""Build the golden ThinkPad dataset: one row per machine variant.

Merges two independent sources:
  * macdat-specs-wide.csv  - variant-level specifications (authoritative for specs)
  * products-site.csv      - IBM export records (authoritative for machine type,
                             model code and export classification)

plus one curated overlay:
  * golden-extras.csv      - bus architecture and CMOS RAM size, which neither
                             source records. Lifted off the captured IBM manual
                             tables; every row cites the page it came from.

Field precedence follows the 730T check: where the two disagree on CPU, MacDat
is variant-accurate while the IBM record carries one processor per machine type.
Disagreements are not silently resolved - they are flagged in `conflicts`.

Usage:
    python tools/build_golden.py
    python tools/build_golden.py --output golden.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

# Hand-verified from parts.md. MacDat has no machine-type column, so this seeds
# the join key; it is unioned with types recovered from the IBM product names.
PAGE_TO_TYPE = {
    "710t": {"2523"},
    "730t": {"2524"},
    "500": {"2603"},
    "510cs": {"2604"},
    "240": {"2609"},
    "340": {"2610"},
    "345": {"2610"},
    "300": {"2615"},
    "355": {"2619"},
    "360": {"2620"},
    "365": {"2625"},
    "390": {"2626"},
    "701": {"2630"},
    "380": {"2635"},
    "385": {"2635"},
    "560": {"2640"},
    "l40sx": {"8543"},
    "ps2-note_n51": {"8551"},
    "ps2-note_n33_sx": {"8551"},
    "cl57sx": {"8554"},
    "750": {"9545"},
    "755": {"9545"},
    "760": {"9546", "9547"},
    "765": {"9546", "9547"},
    "770": {"9548", "9549"},
    "700": {"9552"},
    "720": {"9552"},
}

SPEC_COLUMNS = {
    "Release Date": "release_date",
    "CPU": "cpu",
    "Chipset": "chipset",
    "RAM": "ram",
    "Storage": "storage",
    "Display Options": "display",
    "Graphics Chipset": "graphics",
    "Audio": "audio",
    "Main Battery": "main_battery",
    "CMOS Battery": "cmos_battery",
    "Power Supply": "power_supply",
    "Media Drives": "media_drives",
    "PC Cards": "pc_cards",
    "Networking": "networking",
    "Other I/O": "other_io",
    "BIOS": "bios",
    "Pointing Device": "pointing_device",
}

# IBM data-entry defects confirmed against MacDat/ThinkWiki.
NAME_FIXES = {"THINKPAD 254E/ED": "THINKPAD 365E/ED"}

EXTRA_COLUMNS = ["bus_architecture", "cmos_ram"]


def load_extras(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            row["designator"]: {col: (row.get(col) or "").strip() for col in EXTRA_COLUMNS}
            for row in csv.DictReader(handle)
            if row.get("designator")
        }


def designator(name: str) -> str:
    """'ThinkPad 760ED' -> '760ED', 'i Series 1200' -> '1200'."""
    n = name.upper()
    n = re.sub(r"^(IBM )?(THINKPAD|PS/2 NOTE|PS/55 NOTE|PS/NOTE)\s*", "", n)
    n = re.sub(r"^I[ -]SERIES\s*", "", n)
    return re.sub(r"\s+", "", n)


def expand(name: str) -> set[str]:
    """IBM names pack variants: '760C/CD', '380 & 380D', '365X AND 365XD'."""
    n = NAME_FIXES.get(name.strip(), name).upper().replace("IBM ", "")
    n = re.sub(r"\b(THINKPAD|AND|SERIES|MODELS?|I SERIES)\b", " ", n)
    n = re.sub(r"\b(WITH|INT\.|INTERNATIONAL|SPECIAL BID|ISB|EXP|TOP SELLER).*", " ", n)
    out, base = set(), None
    for part in re.split(r"[/,&\s]+", n):
        part = part.strip()
        m = re.match(r"^(\d{3,4})([A-Z]{0,3})$", part)
        if m:
            base = m.group(1)
            out.add(base + m.group(2))
        elif base and re.match(r"^[A-Z]{1,3}$", part):
            out.add(base + part)
    return out


def speeds(text: str) -> set[int]:
    """MHz in '@90 or 120MHz', '@133, 150, or 166MHz'."""
    out: set[int] = set()
    for chunk in re.findall(r"@\s*([0-9,\s]+(?:or|and)?[0-9,\s]*)MHZ", text.upper()):
        out |= {int(x) for x in re.findall(r"\d{2,4}", chunk)}
    return out


def load_ibm(path: Path):
    by_designator = defaultdict(lambda: {"codes": set(), "cpu": set(), "speed": set(),
                                         "types": set(), "eccn": set(), "names": set()})
    by_type = defaultdict(list)
    for row in csv.DictReader(path.open(encoding="utf-8", newline="")):
        by_type[row["machine_type"]].append(row)
        for variant in expand(row["product_name"]):
            entry = by_designator[variant]
            entry["types"].add(row["machine_type"])
            entry["names"].add(row["product_name"])
            if row["model"]:
                entry["codes"].add(f"{row['machine_type']}-{row['model']}")
            if row["processor_type"]:
                entry["cpu"].add(row["processor_type"])
            if row["processor_speed"].isdigit():
                entry["speed"].add(int(row["processor_speed"]))
            if row["eccn"]:
                entry["eccn"].add(row["eccn"])
    return by_designator, by_type


def build(macdat: Path, products: Path, extras: Path) -> tuple[list[dict], dict[str, int]]:
    ibm, ibm_by_type = load_ibm(products)
    overlay = load_extras(extras)
    rows, used_types = [], set()
    stats = defaultdict(int)

    for rec in csv.DictReader(macdat.open(encoding="utf-8", newline="")):
        key = designator(rec["variant"])
        entry = ibm.get(key)

        # A variant legitimately spans types: 600X is 2645 and the 2646 special-bid
        # type. Prefer the per-variant types the IBM model codes prove (760L is
        # 9547, 760C is 9546); fall back to the page map only when IBM has no row.
        conflicts = []
        mapped = set(PAGE_TO_TYPE.get(rec["page"], set()))
        mapped |= {t for t in re.findall(r"\b(\d{4})\b", rec["variant"] + " " + rec["model"])
                   if t in ibm_by_type}
        if entry and entry["types"]:
            types, origin = set(entry["types"]), "ibm model codes"
            if mapped and not (types & mapped):
                conflicts.append(
                    f"machine_type: map {sorted(mapped)} vs ibm {sorted(types)}"
                )
        else:
            types, origin = mapped, "parts.md map" if mapped else ""
        machine_type = ";".join(sorted(types))
        used_types.update(types)

        if entry:
            mac_speed, ibm_speed = speeds(rec["CPU"]), entry["speed"]
            if mac_speed and ibm_speed and not (mac_speed & ibm_speed):
                conflicts.append(
                    f"cpu_speed: macdat {sorted(mac_speed)} vs ibm {sorted(ibm_speed)}"
                )
        stats["macdat_rows"] += 1
        stats["with_type"] += bool(machine_type)
        stats["with_ibm"] += bool(entry)
        stats["conflicts"] += bool(conflicts)

        row = {
            "machine_type": machine_type,
            "variant": rec["variant"],
            "designator": key,
            "model_group": rec["model"],
            "series": rec["series"],
        }
        row.update({col: rec.get(spec, "") for spec, col in SPEC_COLUMNS.items()})
        row.update(overlay.get(key, {col: "" for col in EXTRA_COLUMNS}))
        stats["with_extras"] += bool(overlay.get(key))
        row.update(
            {
                "ibm_model_codes": ";".join(sorted(entry["codes"])) if entry else "",
                "ibm_product_names": ";".join(sorted(entry["names"])) if entry else "",
                "ibm_processor": ";".join(sorted(entry["cpu"])) if entry else "",
                "eccn": ";".join(sorted(entry["eccn"])) if entry else "",
                "sources": "macdat+ibm" if entry else "macdat",
                "machine_type_source": origin,
                "conflicts": "; ".join(conflicts),
                "macdat_url": rec["url"],
            }
        )
        rows.append(row)

    # Machine types the IBM report covers but MacDat has no page for (docks etc.).
    for machine_type, records in sorted(ibm_by_type.items()):
        if machine_type in used_types:
            continue
        names = sorted({r["product_name"] for r in records})
        codes = sorted({f"{r['machine_type']}-{r['model']}" for r in records if r["model"]})
        cpus = sorted({r["processor_type"] for r in records if r["processor_type"]})
        stats["ibm_only_types"] += 1
        rows.append(
            {
                "machine_type": machine_type,
                "variant": names[0],
                "designator": "",
                "model_group": names[0],
                "series": "",
                "ibm_model_codes": ";".join(codes),
                "ibm_product_names": ";".join(names),
                "ibm_processor": ";".join(cpus),
                "eccn": ";".join(sorted({r["eccn"] for r in records if r["eccn"]})),
                "sources": "ibm",
                "machine_type_source": "ibm record",
                "conflicts": "",
                "macdat_url": "",
            }
        )

    # Truncated product names ("THINKPAD" with no model) break the variant join,
    # so per-variant codes are incomplete for 6 types. The complete per-type list
    # is repeated on every row of that type - denormalised on purpose, so a
    # consumer working page-by-page never has to reopen products-site.csv.
    for row in rows:
        codes: set[str] = set()
        for machine_type in row["machine_type"].split(";"):
            codes |= {
                f"{r['machine_type']}-{r['model']}"
                for r in ibm_by_type.get(machine_type, [])
                if r["model"]
            }
        row["ibm_type_model_codes"] = ";".join(sorted(codes))
    return rows, stats


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--macdat", type=Path, default=root / "macdat-specs-wide.csv")
    parser.add_argument("--products", type=Path, default=root / "products-site.csv")
    parser.add_argument("--extras", type=Path, default=root / "golden-extras.csv")
    parser.add_argument("--output", type=Path, default=root / "golden.csv")
    args = parser.parse_args(argv)

    rows, stats = build(args.macdat, args.products, args.extras)
    fields = (
        ["machine_type", "variant", "designator", "model_group", "series"]
        + list(SPEC_COLUMNS.values())
        + EXTRA_COLUMNS
        + ["ibm_model_codes", "ibm_type_model_codes", "ibm_product_names",
           "ibm_processor", "eccn", "sources", "machine_type_source", "conflicts",
           "macdat_url"]
    )
    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fields, restval="")
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"{args.output}: {len(rows)} rows "
        f"({stats['macdat_rows']} variants + {stats['ibm_only_types']} IBM-only types)\n"
        f"  machine_type resolved : {stats['with_type']}/{stats['macdat_rows']}\n"
        f"  matched to IBM record : {stats['with_ibm']}/{stats['macdat_rows']}\n"
        f"  bus/CMOS overlay      : {stats['with_extras']}/{stats['macdat_rows']}\n"
        f"  flagged conflicts     : {stats['conflicts']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
