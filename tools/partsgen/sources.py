"""Which source documents make up each machine reference.

A machine page draws on one or more manual *parts*: a chapter of an omnibus
HMM volume (found by its bookmark title) or a whole standalone manual. Where
editions overlap, the newest is used and the older one is listed as related.
Chapters shared by several machine types keep only the sections whose titles
name no other model (`models`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Front and back matter that is the same in every manual.
SKIP = (
    r"^Safety Notices",
    r"^Safety Information",
    r"^General Safety",
    r"^Electrical Safety",
    r"^Safety Inspection Guide",
    r"^Handling Electrostatic",
    r"^Grounding Requirements",
    r"^Laser Compliance",
    r"^Notices$",
    r"^Trademarks$",
    r"^Contents$",
    r"^Related Publications",
    r"^Send Us Your Comments",
    r"^We Want Your Comments",
    r"^Phone Numbers",
    r"^Do You Need Technical",
    r"^Problem Determination Tips",
    r"^Acronyms",
    r"^About This Manual",
    r"^Related Diskettes",
    r"^Miscellaneous Information$",
)


@dataclass(frozen=True)
class Part:
    pdf: str
    label: str  # how the page names this manual
    chapter: str | None = None  # bookmark title prefix; None for a whole manual
    models: tuple[str, ...] = ()  # model-number prefixes to keep in a shared chapter
    prefix: str = ""  # anchor prefix, so two manuals can both have "locations"
    skip: tuple[str, ...] = ()  # further section titles (regex) to leave out


@dataclass(frozen=True)
class Sources:
    parts: tuple[Part, ...] = ()
    psref: tuple[int, ...] = ()  # pages of twbook.pdf
    related: tuple[str, ...] = field(default_factory=tuple)  # other PDFs worth listing


V1, V2, V3, V4 = "tpvol1.pdf", "tpvol2.pdf", "tpvol3.pdf", "vol4hmm.pdf"
SHARED_750 = "ThinkPad 355x, 360x, 370C, 750x"

SOURCES: dict[str, Sources] = {
    # Hardware Maintenance Manual Volume 1 (1995)
    "8543": Sources((Part(V1, "HMM Volume 1: Model L40 SX", "Model L40 SX (8543)"),)),
    "2614": Sources((Part(V1, "HMM Volume 1: Model N45SL", "Model N45SL (2614)"),)),
    "8551": Sources((Part(V1, "HMM Volume 1: Model N51", "Model N51 (8551)"),)),
    "8554": Sources((Part(V1, "HMM Volume 1: Model CL57", "Model CL57 (8554)"),)),
    "8573": Sources(
        (Part(V1, "HMM Volume 1: Models P70 and P75", "Model P70 and P75 (8573)"),)
    ),
    "2615": Sources(
        (Part(V1, "HMM Volume 1: ThinkPad 300", "ThinkPad 300 (2615)"),), psref=(4,)
    ),
    "2618": Sources(
        (
            Part(
                V1,
                "HMM Volume 1: ThinkPad 350 and PS/note 425",
                "ThinkPad 350, PS/Note 425 (2618)",
            ),
        ),
        psref=(10,),
    ),
    "2603": Sources(
        (Part(V1, "HMM Volume 1: ThinkPad 500", "ThinkPad 500 (2603)"),), psref=(4, 10)
    ),
    "2604": Sources(
        (Part(V1, "HMM Volume 1: ThinkPad 510", "ThinkPad 510 (2604)"),), psref=(10,)
    ),
    "2523": Sources(
        (Part(V1, "HMM Volume 1: ThinkPad 710T", "ThinkPad 710T (2523)"),), psref=(54,)
    ),
    "3550": Sources(
        (Part(V1, "HMM Volume 1: Expansion Unit", "Expansion Unit (3550)"),)
    ),
    "3545": Sources((Part(V1, "HMM Volume 1: Dock I", "Dock I (3545)"),)),
    "3546": Sources((Part(V1, "HMM Volume 1: Dock II", "Dock II (3546)"),)),
    # Volume 2 (1995)
    "2610": Sources(
        (Part(V2, "HMM Volume 2: ThinkPad 340", "ThinkPad 340x (IBM 2610)"),),
        psref=(9,),
    ),
    "9552": Sources(
        (
            Part(
                V2,
                "HMM Volume 2: ThinkPad 700 and 720",
                "ThinkPad 700, 700C, 720, 720C",
            ),
        ),
        psref=(4, 54),
    ),
    "2630": Sources(
        (
            Part(
                V2,
                "HMM Volume 2: ThinkPad 701C and 701CS",
                "ThinkPad 701C/701CS (2630)",
            ),
        ),
        psref=(53,),
        related=("IBM_ThinkPad_701_HMM.pdf",),
    ),
    "2619": Sources(
        (
            Part(
                V2,
                "HMM Volume 2: ThinkPad 355, 360, 370C, 750 and 755",
                SHARED_750,
                models=("355", "350"),
            ),
        ),
        psref=(11,),
    ),
    "2620": Sources(
        (
            Part(
                V2,
                "HMM Volume 2: ThinkPad 355, 360, 370C, 750 and 755",
                SHARED_750,
                models=("360",),
            ),
        ),
        psref=(12, 13, 14),
    ),
    "9545": Sources(
        (
            Part(
                V2,
                "HMM Volume 2: ThinkPad 370C, 750 and 755",
                SHARED_750,
                models=("370", "750", "755"),
            ),
            Part(
                V2,
                "HMM Volume 2: ThinkPad 755CD and 755CDV",
                "ThinkPad 755CD, 755CDV (9545)",
                prefix="755cd-",
            ),
            Part(
                V2,
                "HMM Volume 2: ThinkPad 755CE, 755CSE, 755CV and 755CX",
                "ThinkPad 755CE, 755CSE, 755CV, 755CX (9545)",
                prefix="755ce-",
            ),
        ),
        psref=(23, 57, 58, 59, 60, 61, 62, 63),
    ),
    # Volume 3 (1996)
    "2625": Sources(
        (
            Part(V3, "HMM Volume 3: ThinkPad 365", "ThinkPad 365 (2625)"),
            Part(
                V3,
                "HMM Volume 3: ThinkPad 365X and 365XD",
                "ThinkPad 365X, 365XD (2625)",
                prefix="365x-",
            ),
        ),
        psref=tuple(range(15, 23)),
    ),
    # Volume 4 (1997) supersedes the Volume 3 chapters for the 380, 560 and 760.
    "2635": Sources(
        (
            Part(V4, "HMM Volume 4: ThinkPad 380 and 385", "ThinkPad 380, 385 (2635)"),
            Part("38xhmm.pdf", "ThinkPad 380XD and 385XD HMM", prefix="380xd-"),
            Part("38zhmm.pdf", "ThinkPad 380Z HMM", prefix="380z-"),
        ),
        psref=tuple(range(24, 35)),
        related=(V3,),
    ),
    "2640": Sources(
        (
            Part(
                V4, "HMM Volume 4: ThinkPad 560 and 560E", "ThinkPad 560, 560E (2640)"
            ),
            Part(
                "560xhmm.pdf",
                "ThinkPad 560X HMM",
                "ThinkPad 560X (2640-60x, 70x)",
                prefix="560x-",
            ),
            Part("56zhmm.pdf", "ThinkPad 560Z HMM", prefix="560z-"),
        ),
        psref=tuple(range(39, 44)),
        related=(V3,),
    ),
    "9546": Sources(
        (
            Part(V4, "HMM Volume 4: ThinkPad 760", "ThinkPad 760 (9546, 9547)"),
            Part(
                V4,
                "HMM Volume 4: ThinkPad 765D and 765L",
                "ThinkPad 765D (9546), 765L (9547)",
                prefix="765-",
            ),
        ),
        psref=tuple(range(64, 79)),
        related=(V3,),
    ),
    "9548": Sources(
        (Part("ibm-service-manual-thinkpad770series.pdf", "ThinkPad 770 Series HMM"),),
        psref=(79, 80, 81, 82),
        related=(V4, "ibm-service-manual-770x.pdf"),
    ),
    "2626": Sources(
        (
            Part("390hmm.pdf", "ThinkPad 390 HMM"),
            Part(
                "37l5153.pdf",
                "ThinkPad 390E HMM",
                "ThinkPad 390E Hardware Maintenance Manual",
                prefix="390e-",
            ),
        ),
        psref=(35, 36, 37, 38),
    ),
    # No maintenance manual in the library: specifications and PSREF only.
    "2609": Sources(psref=(2, 3)),
    "2524": Sources(psref=(55, 56)),
}

PSREF_PDF = "twbook.pdf"
