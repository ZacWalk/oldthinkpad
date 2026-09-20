"""Build the golden ThinkPad dataset: one row per machine variant.

Merges two independent sources:
  * macdat-specs-wide.csv  - variant-level specifications (authoritative for specs)
  * products-site.csv      - IBM export records (authoritative for machine type,
                             model code and export classification)

plus two curated overlays:
  * golden-extras.csv      - bus architecture and CMOS RAM size, which neither
                             source records. Lifted off the captured IBM manual
                             tables and IBM's PSREF; every row cites the page it
                             came from.
  * golden-corrections.csv - survey values that an IBM manual contradicts or
                             fills in. Each row names the value it replaces
                             (`was`) and the manual page that settles it.

Every survey value is normalised on the way in (see "Value normalisation"), so
the dataset says "Intel Pentium, 100, 120 or 133 MHz (soldered TCP package)"
rather than "CPU Type: Soldered TCP | Intel Pentium @100, 120, or 133MHz".
Multi-valued fields keep " | " between items. IBM model codes are repaired the
same way (see model_code).

Field precedence follows the 730T check: where the two disagree on CPU, MacDat
is variant-accurate while the IBM record carries one processor per machine type.
Disagreements are not silently resolved - they are flagged in `conflicts` until
a correction cites the manual page that settles them; the citation then moves
to `evidence`.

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
    # The N33 SX is machine type 8533; it shares the 8551 page with the N51.
    "ps2-note_n33_sx": {"8533"},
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
CORRECTION_COLUMNS = ["designator", "field", "was", "value", "evidence", "source_page"]
# A correction to the field a conflict is about settles that conflict.
CONFLICT_FIELDS = {"cpu_speed": "cpu"}


def load_extras(path: Path) -> dict[str, dict[str, str]]:
    """Per-designator bus/CMOS RAM values, plus the page that evidences them."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            row["designator"]: {
                col: (row.get(col) or "").strip()
                for col in (*EXTRA_COLUMNS, "evidence")
            }
            for row in csv.DictReader(handle)
            if row.get("designator")
        }


def load_corrections(path: Path) -> dict[str, list[dict[str, str]]]:
    """golden-corrections.csv grouped by designator, in file order."""
    out: dict[str, list[dict[str, str]]] = defaultdict(list)
    if not path.exists():
        return out
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            entry = {col: (row.get(col) or "").strip() for col in CORRECTION_COLUMNS}
            if entry["designator"] and entry["field"]:
                out[entry["designator"]].append(entry)
    return out


# ---------------------------------------------------------------------------
# Value normalisation
#
# The survey states one fact many ways ("133MHz", "@133MHz", "IBM BIOS w/ Easy
# Setup", "Type: EDO, 1x 144-pin Slot") and mixes its author's asides in with
# the data ("Requires Adapter: Sort of, has a cable inside", "I believe this
# includes ..."). One normaliser per column gives every page the same phrasing:
# units are spaced ("133 MHz"), counts use "×", sentence case throughout, and
# multi-valued fields keep " | " between items while the clauses of a single
# item are joined with "; ".
#
# The rules only rephrase. They never add a fact, and whatever the source marks
# as unknown or uncertain is dropped, because a blank cell is deliberate. A
# fact that needs changing goes in golden-corrections.csv with the manual page
# that proves it. Every rule is idempotent - normalising a normalised value
# changes nothing - so corrections are written in the house style directly.
# ---------------------------------------------------------------------------

SEP = " | "
UNKNOWN = {"", "unknown", "n/a", "none listed", "unknown pci"}
# The survey author's own guesses are not data.
SPECULATION_RE = re.compile(
    r"\s*\((?:I think|I believe|maybe|probably|would have been)\b[^)]*\)"
    r"|^\s*(?:I think so|I believe\b.*|Unknown if\b.*)$",
    re.IGNORECASE,
)
UNIT_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(KB|MB|GB|MHz|GHz|Kbps|Mbps)\b")
OXFORD_RE = re.compile(r"(\d(?: ?(?:KB|MB|GB|MHz|GHz))?),\s+(or|and)\b")
COUNT_RE = re.compile(r"\b(\d+)x\s+(?=\S)")
RESOLUTION_RE = re.compile(r"\b(\d{3,4})\s*x\s*(\d{3,4})\b")


def _items(value: str) -> list[str]:
    """Split on the survey's '|' separator, dropping its '- ' bullets and unknowns."""
    out = []
    for item in (value or "").split("|"):
        item = SPECULATION_RE.sub("", item.strip().lstrip("-").strip()).strip()
        if item and item.lower() not in UNKNOWN:
            out.append(" ".join(item.split()))
    return out


def _join(items: list[str]) -> str:
    return SEP.join(item for item in items if item)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _units(text: str) -> str:
    """'133MHz' -> '133 MHz'; '100, 120, or 133 MHz' -> '100, 120 or 133 MHz'."""
    text = UNIT_RE.sub(r"\1 \2", text)
    text = OXFORD_RE.sub(r"\1 \2", text)
    text = re.sub(r"\bw/\s*", "with ", text)
    return " ".join(text.split())


def _counts(text: str) -> str:
    """'1x 144-pin slot' -> '1 × 144-pin slot'."""
    return COUNT_RE.sub(r"\1 × ", text)


def _release(value: str) -> str:
    value = " ".join(value.split())
    # "2000?" is the survey guessing; never publish a guess as a date.
    if "?" in value or value.lower() in UNKNOWN:
        return ""
    return re.sub(r"^~\s*", "about ", value)


def _package(text: str) -> str:
    """'Soldered TCP (on daughtercard)' -> 'soldered TCP package on a daughtercard'."""
    if text.lower() in UNKNOWN or re.search(r"\bI (?:think|believe)\b", text, re.I):
        return ""
    match = re.fullmatch(r"soldered (QFP|TCP|BGA)( \(on daughtercard\))?", text, re.I)
    if match:
        return f"soldered {match.group(1).upper()} package" + (
            " on a daughtercard" if match.group(2) else ""
        )
    match = re.fullmatch(r"MMC-?(\d)", text, re.I)
    if match:
        return f"MMC-{match.group(1)} module"
    # "Socket 479 (Banias/Dothan)" is itself printed in brackets after the chip.
    return re.sub(r"^(Socket \d+) \(([^)]*)\)$", r"\1, \2", text)


def _chip(item: str) -> str:
    """'Intel Pentium MMX "Tillamook" @200 or 233MHz' -> 'Intel Pentium MMX (Tillamook), 200 or 233 MHz'."""
    item = re.sub(r'\s*"([^"]+)"', r" (\1)", item)
    item = re.sub(r"\s*@\s*", ", ", item)
    item = re.sub(
        r"\s*\((\d+(?:\.\d+)?)\s*MHz upgradeable\)",
        r", upgradeable to \1 MHz",
        item,
        flags=re.I,
    )
    item = re.sub(r"\s*\((upgradeable to [^)]*)\)", r", \1", item, flags=re.I)
    item = re.sub(
        r"\b(Coprocessor|Support|Socketed|Optional)\b",
        lambda m: m.group(1).lower(),
        item,
    )
    return _cap(_units(item))


def _cpu(value: str) -> str:
    package, chips = "", []
    for part in (value or "").split("|"):
        match = re.match(r"\s*CPU Type:\s*(.*)$", part.strip(), re.I)
        if match:
            # Checked before _items strips "(I think)", which would turn a guess
            # about the package into a statement.
            package = _package(match.group(1).strip())
        else:
            chips.extend(_chip(item) for item in _items(part))
    if package:
        # Stated on each processor so a list item never depends on its neighbour.
        chips = [
            f"{c} ({package})" if re.search(r"\d (?:MHz|GHz)\b", c) else c
            for c in chips
        ]
    return _join(chips)


def _chipset(value: str) -> str:
    value = " ".join(value.split())
    if value.lower() in UNKNOWN:
        return ""
    value = re.sub(r"\bOpti\b", "OPTi", value)
    value = re.sub(r"\bPico Power\b", "PicoPower", value)
    value = re.sub(r"\b440ZXm\b", "440ZXM", value)
    value = re.sub(r"(\w),\s+or\b", r"\1 or", value)
    return re.sub(r"^ALI\b", "ALi", value)


def _bus(value: str) -> str:
    return _join([re.sub(r"\bBus\b", "bus", item) for item in _items(value)])


def _amount(text: str) -> str:
    """Memory sizes: '8MB Soldered' -> '8 MB soldered'; '32Mb' is a typo for MB."""
    text = SPECULATION_RE.sub("", text).strip()
    if text.lower() in UNKNOWN:
        return ""
    text = re.sub(r"(\d)\s*Mb\b", r"\1MB", text)
    text = re.sub(r"\b(Soldered|Standard)\b", lambda m: m.group(1).lower(), text)
    return _units(text)


def _memory_type(text: str) -> str:
    if text.lower() in UNKNOWN:
        return ""
    if text.lower() == "proprietary":
        return "proprietary memory"
    text = re.sub(r"\bIC DRAM\b(?! card)", "IC DRAM card", text)
    text = re.sub(r"\b72-pin\b(?! SIMM| slot| module)", "72-pin module", text)
    text = re.sub(
        r"\b(Slots?|Parity|Proprietary|Socket)\b", lambda m: m.group(1).lower(), text
    )
    return _units(_counts(text))


def _ram(value: str) -> str:
    """'Type: EDO, 1x 144-pin Slot | Standard: 8MB Soldered | Maximum: 72MB'
    -> 'Standard 8 MB soldered; maximum 72 MB; EDO, 1 × 144-pin slot'."""
    fields: dict[str, str] = {}
    rest = []
    for item in _items(value):
        match = re.match(r"(Type|Standard|Maximum):\s*(.*)$", item, re.I)
        if match:
            fields[match.group(1).lower()] = match.group(2).strip()
        else:
            rest.append(_units(item))
    clauses = []
    standard = _amount(fields.get("standard", ""))
    maximum = _amount(fields.get("maximum", ""))
    if standard:
        clauses.append(f"standard {standard}")
    if maximum:
        clauses.append(f"maximum {maximum}")
    clauses.append(_memory_type(fields.get("type", "")))
    return _cap("; ".join(c for c in clauses + rest if c))


# What the survey's "Requires Adapter" answer means for someone fitting a drive.
DRIVE_ADAPTER = {
    "yes": "drive adapter required",
    "no": "no drive adapter required",
    "yes, cable": "adapter cable required",
    "sort of, has a cable inside": "drive connects through an internal cable",
}


def _capacity(text: str) -> str:
    text = text.strip()
    # "80MB?" is the survey guessing.
    if text.lower() in UNKNOWN or "?" in text:
        return ""
    text = re.sub(r"(\d ?[KMG]B)\.\s+", r"\1, ", text)  # "540MB. 810MB"
    text = re.sub(r"(\d)\s*([MG])b\b", r"\1\2B", text)  # "60Gb" is a typo for GB
    text = re.sub(r"\b(Optional|None)\b", lambda m: m.group(1).lower(), text)
    return _units(_counts(text))


def _storage(value: str) -> str:
    """'2.5" IDE | Requires Adapter: Yes | Standard: 170 or 340MB'
    -> '2.5" IDE: 170 or 340 MB; drive adapter required'."""
    interface, capacity, adapter, rest = "", "", "", []
    for item in (value or "").split("|"):
        item = " ".join(item.strip().lstrip("-").split())
        match = re.match(r"(Requires Adapter|Standard):\s*(.*)$", item, re.I)
        if match:
            if match.group(1).lower() == "standard":
                capacity = _capacity(match.group(2))
            else:
                # "Unknown" and "I think so" are not answers.
                adapter = DRIVE_ADAPTER.get(match.group(2).strip().lower(), "")
        elif item and item.lower() not in UNKNOWN:
            if interface:
                rest.append(item)
            else:
                interface = item
    interface = re.sub(r"\bSolid State\b", "solid-state", interface)
    if interface == "PCMCIA":
        interface = "PCMCIA hard disk"
    text = interface
    if capacity == "optional":
        text = f"{interface} (optional)"
    elif capacity:
        text = f"{interface}: {capacity}" if interface else capacity
    return "; ".join(c for c in [text, *rest, adapter] if c)


def _panel(item: str) -> str:
    """'12.1" HPA/Passive Matrix LCD @800x600' -> '12.1" HPA passive matrix, 800 × 600'."""
    pen = re.compile(r"\s*\bw/\s*pen touch(?: support)?", re.I)
    has_pen = bool(pen.search(item))
    item = pen.sub("", item)
    item = re.sub(r"\s*@\s*", ", ", item)
    item = RESOLUTION_RE.sub(r"\1 × \2", item)
    item = re.sub(r"\bHPA/Passive Matrix\b", "HPA passive matrix", item)
    item = re.sub(
        r"\b(Backlit|Transflective|Active|Passive|Matrix|Monochrome)\b",
        lambda m: m.group(1).lower(),
        item,
    )
    item = re.sub(r"\s+LCD\b", "", item)
    item = re.sub(r"\bGr[ae]yscale\b", "greyscale", item, flags=re.I)
    item = re.sub(r"\bColou?r\b", "colour", item, flags=re.I)
    # Every active-matrix panel in these machines is colour, so saying so only
    # makes identical panels look different.
    item = re.sub(r"\b(active matrix) colour\b", r"\1", item)
    item = re.sub(r"\s+,", ",", " ".join(item.split()))
    if has_pen:
        item += ", with pen input"
    return _cap(item)


def _display(value: str) -> str:
    return _join([_panel(item) for item in _items(value)])


def _graphics(value: str) -> str:
    """'Trident Cyber9382 | VRAM: 1MB' -> 'Trident Cyber9382, 1 MB video memory'."""
    chips, memory = [], []
    for item in _items(value):
        match = re.match(r"VRAM:\s*-?\s*(.*)$", item, re.I)
        if match or memory:
            # Everything after "VRAM:" describes the memory, even across items.
            part = _amount(match.group(1) if match else item)
            memory.append(re.sub(r"^Up to\b", "up to", part))
        elif not re.match(r"(one of the following|either)\b", item, re.I):
            chips.append(_units(re.sub(r"\bCyber (\d{4})", r"Cyber\1", item)))
    text = " or ".join(part for part in memory if part)
    text = f"{text} video memory" if text else ""
    if len(chips) == 1:
        return chips[0] + (f", {text}" if text else "")
    return _join([*chips, _cap(text)])


def _audio(value: str) -> str:
    """'Crystal CS4237B | - Stereo Speakers | - Microphone'
    -> 'Crystal CS4237B with stereo speakers and microphone'."""
    items = _items(value)
    if not items:
        return ""
    speakers = re.compile(r"(stereo|mono) speakers?|(no internal )?microphone", re.I)
    head = "" if speakers.fullmatch(items[0]) else items[0]
    head = re.sub(r"^PC Speaker$", "PC speaker", head)
    head = re.sub(r"\b(MDSP\d+) DSP\b", r"\1", head)
    head = re.sub(r"\(Optional\)", "(optional)", head)
    extras = [
        re.sub(r"\bstereo speaker\b", "stereo speakers", e.lower())
        for e in items[1 if head else 0 :]
    ]
    if not head:
        return _cap(_and(extras))
    return _units(head + (f" with {_and(extras)}" if extras else ""))


def _main_battery(value: str) -> str:
    out = []
    for item in _items(value):
        item = re.sub(r"\bLithium[ -]Ion\b", "lithium-ion", item, flags=re.I)
        item = re.sub(r"\bSealed Lead Acid\b", "sealed lead-acid", item, flags=re.I)
        item = re.sub(r"^(\d+) or (\d+) (\w+) Batteries$", r"\3, \1 or \2 packs", item)
        item = re.sub(r"^(\d+)x (\w+) Batteries$", r"\2, \1 packs", item)
        item = re.sub(r"\b(\d+)x Alkaline AAs\b", r"\1 × AA alkaline cells", item)
        item = re.sub(r"\((\d+) cell\)", r"(\1-cell)", item)
        item = re.sub(r"\((\d+) or (\d+) cell\)", r"(\1- or \2-cell)", item)
        item = item.replace("(Penitum only)", "(Pentium models only)")
        item = item.replace(
            "(Optional, later became standard)", "(optional, later standard)"
        )
        item = re.sub(
            r"\((Smart|Standard)\)", lambda m: f"({m.group(1).lower()})", item
        )
        item = re.sub(r"(\d)\s*V\b", r"\1 V", item)
        item = re.sub(r"(\d)\s*(m?)A[hH]\b", r"\1 \2Ah", item)
        out.append(_cap(_units(_counts(item))))
    return _join(out)


def _cmos_battery(value: str) -> str:
    """'CR1220 Lithium (Socketed)' -> 'CR1220 lithium cell (socketed)'."""
    out = []
    for item in _items(value):
        item = re.sub(
            r"\b(Lithium|Coin|Cell|Battery|Reserve|Barrel|Stick|Socketed|Soldered|Proprietary)\b",
            lambda m: m.group(1).lower(),
            item,
        )
        # A bare "1220 Lithium" names the cell, not the chemistry alone.
        item = re.sub(
            r"\blithium(?=\s*(?:\((?:socketed|soldered)\))?$)", "lithium cell", item
        )
        out.append(_cap(" ".join(item.split())))
    return _join(out)


def _power(value: str) -> str:
    out = []
    for item in _items(value):
        item = re.sub(r"^External,\s*", "", item)
        item = re.sub(r"\bJack\b", "jack", item)
        item = re.sub(r"\bAC Adapter\b", "AC adapter", item)
        item = re.sub(r"\bCenter Negative\b", "centre negative", item)
        item = re.sub(r"(\d+(?:\.\d+)?)\s*v\b", r"\1 V", item, flags=re.I)
        item = re.sub(r"(\d+(?:\.\d+)?)\s*A\b", r"\1 A", item)
        out.append(_cap(item))
    return _join(out)


def _media(value: str) -> str:
    out = []
    for item in _items(value):
        item = re.sub(r"\b(\d+)[xX]\s+(CD|DVD)", r"\1× \2", item)
        item = re.sub(r"\bUltra[Bb]ay\b", "UltraBay", item)
        item = re.sub(
            r"^None, (?:supports external floppy drive|external FDD supported|external floppy drive supported)$",
            "None; external floppy drive supported",
            item,
        )
        item = re.sub(r"^None, external only$", "None; external drives only", item)
        item = re.sub(r"^(UltraBay(?: \w+)?) - ", r"\1: ", item)
        item = re.sub(r"(?<!as) standard$", " as standard", item)
        item = re.sub(r"^((?:CD|DVD)-ROM) Standard$", r"\1 drive (standard)", item)
        item = re.sub(r"\b3 Spindle\b", "three-spindle", item)
        item = re.sub(
            r"\b(Floppy|Drives?|Optional|Original|No|Support|Internal)\b",
            lambda m: m.group(1).lower(),
            item,
        )
        item = item.replace("(removeable)", "(removable)")
        out.append(_cap(_units(item)))
    return _join(out)


def _pc_cards(value: str) -> str:
    out = []
    for item in _items(value):
        item = re.sub(r"^(\d+)x PCMCIA/CardBus Slots?\b", r"\1 × CardBus", item)
        item = re.sub(r"^(\d+)x (\S+) Slots?\b", r"\1 × \2", item)
        item = re.sub(r"(Type I+)/(\d+)x", r"\1 or \2x", item)
        item = re.sub(r"\bZoomVideo Support\b", "Zoomed Video support", item)
        item = re.sub(r"\bZoomVideo\b", "Zoomed Video", item)
        item = re.sub(
            r"\((Lower|Upper) slot", lambda m: f"({m.group(1).lower()} slot", item
        )
        item = re.sub(r"\bController\b", "controller", item)
        out.append(_cap(_units(_counts(item))))
    return _join(out)


def _networking(value: str) -> str:
    out = []
    for item in _items(value):
        item = "None" if item == "No" else re.sub(r"\(Optional\)", "(optional)", item)
        out.append(_units(item))
    return _join(out)


PORT_NAMES = {
    "vga out": "VGA out",
    "vga out (requires dongle)": "VGA out (needs a dongle)",
    "dock connector": "Docking connector",
    "dock connector (some models)": "Docking connector (some models)",
    "dock (ultrabase) connector": "Docking connector (UltraBase)",
    "port replicator connector": "Port replicator connector",
    "external fdd connector": "External floppy connector",
    "external fdd port": "External floppy connector",
    "external floppy": "External floppy connector",
    "external floppy connector": "External floppy connector",
    "external fdd connector (if ultrabay thick model)": "External floppy connector (UltraBay Thick models)",
    "external fdd/parallel port (requires dongle)": "External floppy/parallel port (needs a dongle)",
    "external floppy/serial port": "External floppy/serial port",
    "proprietary parallel/external fdd port": "Parallel/external floppy port (proprietary)",
    "parallel (proprietary connector)": "Parallel (proprietary connector)",
    "mic in": "Microphone in",
    "line in": "Line in",
    "line out": "Line out",
    "line in (models w/ sound)": "Line in (models with sound)",
    "line out (models w/ sound)": "Line out (models with sound)",
    "headphone out": "Headphone out",
    "s-video in": "S-Video in",
    "s-video out": "S-Video out",
    "s-video out (optional)": "S-Video out (optional)",
    "s-video out (some models)": "S-Video out (some models)",
    "composite in": "Composite in",
    "composite in (optional)": "Composite in (optional)",
    "composite out": "Composite out",
    "composite out (optional)": "Composite out (optional)",
    "proprietary midi/game port": "MIDI/game port (proprietary)",
    "proprietary multimedia connector": "Multimedia connector (proprietary)",
    "proprietary multimedia ports for composite/s-video in/out and midi/game port": "Multimedia ports for composite and S-Video in/out and MIDI/game port (proprietary)",
    "proprietary video out": "Video out (proprietary)",
    "proprietary keyboard/mouse connector": "Keyboard/mouse connector (proprietary)",
    "at expansion bus connector": "AT expansion bus connector",
    "expansion bus port": "Expansion bus port",
    "expansion connector": "Expansion connector",
    "expansion port": "Expansion port",
    "microchannel expansion bus": "Micro Channel expansion bus",
    "microchannel expansion bus port": "Micro Channel expansion bus port",
    "mouse port": "Mouse port",
    "numpad port": "Numeric keypad port",
}
# Reading order for a port list, so variants can be compared line by line.
# Matched against the start of each port's name; anything else keeps its place
# at the end.
PORT_ORDER = [
    "parallel",
    "serial",
    "vga",
    "video out",
    "s-video",
    "composite",
    "ps/2",
    "mouse",
    "keyboard",
    "numeric",
    "usb",
    "ieee1394",
    "scsi",
    "docking",
    "port replicator",
    "at expansion",
    "expansion",
    "micro channel",
    "ultraport",
    "external floppy",
    "midi",
    "multimedia",
    "microphone",
    "audio input",
    "line in",
    "line out",
    "audio output",
    "headphone",
    "audio jacks",
    "infrared",
]


def _port_rank(item: str) -> int:
    lowered = re.sub(r"^\d+ × ", "", item.lower())
    return next(
        (i for i, word in enumerate(PORT_ORDER) if lowered.startswith(word)),
        len(PORT_ORDER),
    )


def _ports(value: str) -> str:
    out = []
    for item in _items(value):
        item = re.sub(r"^1x\s+", "", item)
        item = PORT_NAMES.get(item.lower(), item)
        out.append(_cap(_units(_counts(item))))
    return _join(sorted(out, key=_port_rank))


def _bios(value: str) -> str:
    value = " ".join(value.split())
    if value.lower() in UNKNOWN:
        return ""
    if value.upper().startswith("IBM") and re.search(r"easy[ -]setup", value, re.I):
        return "IBM BIOS with Easy-Setup"  # IBM's own spelling
    if value == "IBM SurePath Setup":
        return "IBM BIOS with SurePath Setup"
    value = re.sub(r"^IBM(?! BIOS)", "IBM BIOS", value)
    return re.sub(r"^(Phoenix|Zenith)$", r"\1 BIOS", value)


def _pointing(value: str) -> str:
    return _join(
        ["Pen (digitiser)" if item == "Pen Touch" else item for item in _items(value)]
    )


def _plain(value: str) -> str:
    return _join([_units(item) for item in _items(value)])


NORMALISERS = {
    "release_date": _release,
    "cpu": _cpu,
    "chipset": _chipset,
    "bus_architecture": _bus,
    "ram": _ram,
    "cmos_ram": _plain,
    "storage": _storage,
    "display": _display,
    "graphics": _graphics,
    "audio": _audio,
    "main_battery": _main_battery,
    "cmos_battery": _cmos_battery,
    "power_supply": _power,
    "media_drives": _media,
    "pc_cards": _pc_cards,
    "networking": _networking,
    "other_io": _ports,
    "bios": _bios,
    "pointing_device": _pointing,
}

# Values too irregular for a rule. Phrasing only - no fact differs from the
# survey's own text.
EXACT = {
    (
        "chipset",
        "Intel 430TX (MMX models) or 440BX (PII models)",
    ): "Intel 430TX (Pentium MMX models) | Intel 440BX (Pentium II models)",
    (
        "graphics",
        "One of the following: | - Silicon Motion LynxEM+ (SM712) | "
        "- Silicon Motion LynxEM4+ (SM712) | VRAM: 2 or 4MB",
    ): "Silicon Motion LynxEM+ or LynxEM4+ (SM712), 2 or 4 MB video memory",
    (
        "graphics",
        "Trident Cyber9320 (SVGA) or Cyber9385 (XGA) | VRAM: 1MB (SVGA) or 2MB (XGA)",
    ): "Trident Cyber9320, 1 MB video memory (SVGA models) | "
    "Trident Cyber9385, 2 MB video memory (XGA models)",
    ("main_battery", "Lithium Ion or NiMH"): "NiMH or lithium-ion",
    (
        "media_drives",
        'UltraBay Thick supporting the following: | - 3.5" 1.44MB Floppy Drive | '
        '- 3.5" 2.88MB Floppy Drive | - CD-ROM Drive | - PCMCIA Module | - 2nd HDD | '
        "- 2nd Battery | - Wireless CDPD Modem | - Wireless ARDIS Modem | - TV Tuner | "
        "- ZIP 100 Drive | - Travel Bezel",
    ): 'UltraBay Thick, taking a 3.5" 1.44 MB or 2.88 MB floppy drive, CD-ROM drive, PCMCIA '
    "module, second hard disk, second battery, CDPD or ARDIS wireless modem, TV tuner, "
    "Zip 100 drive or travel bezel",
    (
        "media_drives",
        'Ultrabay II | - Optional DVD-ROM (standard on 14.1" models)',
    ): 'UltraBay II | DVD-ROM drive (optional; standard on 14.1" models)',
    (
        "media_drives",
        "Ultrabay II | - Optional DVD-ROM",
    ): "UltraBay II | DVD-ROM drive (optional)",
    (
        "pc_cards",
        "1x PCMCIA Type II (Hard Disk Model) or 3x PCMCIA Type II (Solid State Model)",
    ): "1 × PCMCIA Type II (hard disk models) or 3 × Type II (solid-state models)",
    (
        "pc_cards",
        "Two PCMCIA slots: | - Slot 1 holds 2x Type II or 1x Type III Cards, or 1x Type II "
        "if memory expansion is installed | - Slot 2 holds the hard drive (if installed, "
        "otherwise it can hold 2x Type II or 1x Type III cards)",
    ): "2 × PCMCIA | Slot 1: 2 × Type II or 1 × Type III (1 × Type II with a memory card fitted) | "
    "Slot 2: the PCMCIA hard disk if fitted, otherwise 2 × Type II or 1 × Type III",
}


def normalise(column: str, value: str) -> str:
    """House-style form of one dataset value; unknown columns pass through."""
    value = (value or "").strip()
    if (column, value) in EXACT:
        return EXACT[(column, value)]
    handler = NORMALISERS.get(column)
    return handler(value) if handler else value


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


def model_code(raw: str) -> str:
    """IBM's export records key a letter O where IBM's own documents print a zero:
    2640-B0U (twbook.pdf p.43), 9547-U0A and U0R (twbook.pdf p.64), 9545-E0C to
    L0G (Thinkpad_Online_Reference.pdf p.4). No model code needs a letter O, and
    none is recorded in both spellings."""
    return raw.strip().replace("O", "0")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_ibm(path: Path):
    by_designator = defaultdict(
        lambda: {
            "codes": set(),
            "cpu": set(),
            "speed": set(),
            "types": set(),
            "eccn": set(),
            "names": set(),
        }
    )
    by_type = defaultdict(list)
    for row in _read(path):
        row["model"] = model_code(row["model"])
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


def build(
    macdat: Path, products: Path, extras: Path, corrections: Path | None = None
) -> tuple[list[dict], dict[str, int]]:
    ibm, ibm_by_type = load_ibm(products)
    overlay = load_extras(extras)
    fixes = load_corrections(corrections) if corrections else {}
    rows, used_types = [], set()
    stats = defaultdict(int)

    for rec in _read(macdat):
        key = designator(rec["variant"])
        entry = ibm.get(key)

        # A variant legitimately spans types: 600X is 2645 and the 2646 special-bid
        # type. Prefer the per-variant types the IBM model codes prove (760L is
        # 9547, 760C is 9546); fall back to the page map only when IBM has no row.
        conflicts = []
        mapped = set(PAGE_TO_TYPE.get(rec["page"], set()))
        mapped |= {
            t
            for t in re.findall(r"\b(\d{4})\b", rec["variant"] + " " + rec["model"])
            if t in ibm_by_type
        }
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

        row = {
            "machine_type": machine_type,
            "variant": rec["variant"],
            "designator": key,
            "model_group": rec["model"],
            "series": rec["series"],
        }
        extra = overlay.get(key, {})
        raw = {col: rec.get(spec, "") for spec, col in SPEC_COLUMNS.items()}
        raw.update({col: extra.get(col, "") for col in EXTRA_COLUMNS})
        row.update({col: normalise(col, value) for col, value in raw.items()})
        stats["with_extras"] += bool(extra)

        evidence = []
        extra_fields = [col for col in EXTRA_COLUMNS if extra.get(col)]
        if extra_fields and extra.get("evidence"):
            evidence.append(f"{'/'.join(extra_fields)}: {extra['evidence']}")
        for fix in fixes.get(key, []):
            field = fix["field"]
            # Two rows can share the same designator and original spec, e.g.
            # the PS/2 and PS/55 N51 SLC. Scope those fixes to the source page.
            if (
                field not in raw
                or raw[field].strip() != fix["was"]
                or (fix["source_page"] and rec["page"] != fix["source_page"])
            ):
                continue
            fix["applied"] = True
            row[field] = fix["value"]
            settled = [
                c for c in conflicts if CONFLICT_FIELDS.get(c.split(":")[0]) == field
            ]
            conflicts = [c for c in conflicts if c not in settled]
            note = f"{field}: {fix['evidence']}"
            if settled:
                note += f" (settles {', '.join(settled)})"
                stats["settled_conflicts"] += len(settled)
            evidence.append(note)
            stats["corrections"] += 1

        stats["macdat_rows"] += 1
        stats["with_type"] += bool(machine_type)
        stats["with_ibm"] += bool(entry)
        stats["conflicts"] += bool(conflicts)
        row.update(
            {
                "ibm_model_codes": ";".join(sorted(entry["codes"])) if entry else "",
                "ibm_product_names": ";".join(sorted(entry["names"])) if entry else "",
                "ibm_processor": ";".join(sorted(entry["cpu"])) if entry else "",
                "eccn": ";".join(sorted(entry["eccn"])) if entry else "",
                "sources": "macdat+ibm" if entry else "macdat",
                "machine_type_source": origin,
                "conflicts": "; ".join(conflicts),
                "evidence": "; ".join(evidence),
                "macdat_url": rec["url"],
            }
        )
        rows.append(row)

    # Machine types the IBM report covers but MacDat has no page for (docks etc.).
    for machine_type, records in sorted(ibm_by_type.items()):
        if machine_type in used_types:
            continue
        names = sorted({r["product_name"] for r in records})
        codes = sorted(
            {f"{r['machine_type']}-{r['model']}" for r in records if r["model"]}
        )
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
                "evidence": "",
                "macdat_url": "",
            }
        )

    # A correction that matched no row would silently never apply: either its
    # designator is wrong or the survey has moved on since the manual was
    # checked. Re-check it against the manual rather than overwrite unseen.
    for key, entries in sorted(fixes.items()):
        for fix in entries:
            if not fix.get("applied"):
                stats["stale_corrections"] += 1
                print(
                    f"warning: correction {key}.{fix['field']} expects {fix['was']!r} "
                    f"but no survey row has it; skipped",
                    file=sys.stderr,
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


FIELDS = (
    ["machine_type", "variant", "designator", "model_group", "series"]
    + list(SPEC_COLUMNS.values())
    + EXTRA_COLUMNS
    + [
        "ibm_model_codes",
        "ibm_type_model_codes",
        "ibm_product_names",
        "ibm_processor",
        "eccn",
        "sources",
        "machine_type_source",
        "conflicts",
        "evidence",
        "macdat_url",
    ]
)


def write(rows: list[dict], output: Path) -> None:
    with output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, FIELDS, restval="")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--macdat", type=Path, default=root / "macdat-specs-wide.csv")
    parser.add_argument("--products", type=Path, default=root / "products-site.csv")
    parser.add_argument("--extras", type=Path, default=root / "golden-extras.csv")
    parser.add_argument(
        "--corrections", type=Path, default=root / "golden-corrections.csv"
    )
    parser.add_argument("--output", type=Path, default=root / "golden.csv")
    args = parser.parse_args(argv)

    rows, stats = build(args.macdat, args.products, args.extras, args.corrections)
    write(rows, args.output)

    print(
        f"{args.output}: {len(rows)} rows "
        f"({stats['macdat_rows']} variants + {stats['ibm_only_types']} IBM-only types)\n"
        f"  machine_type resolved : {stats['with_type']}/{stats['macdat_rows']}\n"
        f"  matched to IBM record : {stats['with_ibm']}/{stats['macdat_rows']}\n"
        f"  bus/CMOS overlay      : {stats['with_extras']}/{stats['macdat_rows']}\n"
        f"  manual corrections    : {stats['corrections']}"
        f" ({stats['settled_conflicts']} conflicts settled, {stats['stale_corrections']} stale)\n"
        f"  flagged conflicts     : {stats['conflicts']}",
        file=sys.stderr,
    )
    return 1 if stats["stale_corrections"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
