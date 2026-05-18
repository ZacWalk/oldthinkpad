"""Guarded, one-rule-at-a-time repairs for capture artefacts in the parts pages.

Each rule is narrow, idempotent, and reports before it writes. Rules operate on
the raw source with string surgery rather than a DOM round-trip, because
BeautifulSoup re-serialisation rewrites ~26% of these files (it collapses
multi-line attributes) and would bury a two-line fix in an unreviewable diff.

Rules:
  dash-rules     delete elements whose entire content is a run of 20+ dashes.
                 These are table row separators from the source manuals, not
                 horizontal rules - rendering them as <hr> would be wrong.
  ascii-elbows   delete cells/items whose entire content is a "+---+" flowchart
                 connector elbow.
  nbsp-runs      collapse runs of non-breaking spaces used as column padding.
                 They cannot line-break, so a padded list item forces the whole
                 page into horizontal scroll. Content inside <pre> is left
                 alone, where the alignment is load-bearing.
  empty-rows     delete table rows whose cells are all blank. The source
                 listings are fixed-width text in which a blank line separates
                 groups; the capture turned each one into a row. A cell holding
                 only an <img> is NOT blank - several status-indicator tables
                 are entirely icons - so the rule matches on markup, not on
                 extracted text. Also drops a thead/tbody, table and
                 table-scroll wrapper left with nothing in it.
  unnest-links   remove the outer of two identical nested <a class="img-full">.
                 An <a> may not contain another <a>, so browsers reparse these.
                 link-images produced them: its "already linked" guard looks
                 back 220 characters and is fooled by a complete earlier anchor.
  fn-key-table   rebuild the TV Tuner On-Screen Message table in "Using the
                 Function Key". Six pages kept it as fixed-width text in one
                 <p> padded with non-breaking spaces, which HTML cannot align.
                 9548 carries the same content as a real table; this rule
                 restores that shape. Wording is taken verbatim from 9548.
  fax-modem      rebuild the Fax/Modem Checkout flowchart. The captures lost
                 IBM's step numbers on most pages, shredded the prose one <li>
                 per wrapped source line, left "Yes No-+007|" leader art behind,
                 and duplicated the whole procedure inside <div class="callouts">.
                 9552 kept all 16 steps and is the content master. Each page's
                 own <h3> and mt-source link are preserved.
  source-note    delete the generated "Source: teardown-level specification
                 survey..." line. specs.py no longer emits it.
  dead-tables    delete tables left with a header and no data rows at all. The
                 body was lost in the capture and cannot be recovered from the
                 page. A single-cell header holding prose rather than a column
                 name is kept as a <p> first, so no wording is dropped.
  wrap-tables    put each data table in a <div class="table-scroll">. Some of
                 the captured tables are 37 cells wide and would otherwise widen
                 the page itself rather than scrolling on their own.
  link-images    wrap each figure in a link to the full-size scan. The captures
                 are portrait diagrams up to 955 px tall, so they are capped in
                 CSS for readability; the link keeps the detail reachable
                 without needing JavaScript.

Deliberately NOT automated: de-duplicating the flattened copy of a section that
some pages carry inside <div class="callouts">. Only one page (9552) actually
exhibits it, and the block carries a Note that appears nowhere else, so a
blanket rule either destroys that Note or fires on ordinary Note callouts that
legitimately restate body text. See tools/repair_worklist.json.

    python -m tools.reconcile_parts.repair --list
    python -m tools.reconcile_parts.repair dash-rules
    python -m tools.reconcile_parts.repair dash-rules --apply
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path
import re

PARTS_DIR = Path("web/templates/parts")

DASH = r"[-\u2010-\u2015]{20,}"
ELBOW = r"\+[-\u2010-\u2015]{3,}\+"

# Whole-element matches only: the element must contain nothing but the artefact
# (optionally preceded by <br/>), so no real content can be caught.
DASH_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("li", re.compile(rf"[ \t]*<li>\s*(?:<br\s*/?>\s*)*{DASH}\s*</li>\n?")),
    ("p", re.compile(rf"[ \t]*<p>\s*(?:<br\s*/?>\s*)*{DASH}\s*</p>\n?")),
    ("tr", re.compile(rf"[ \t]*<tr>\s*<td[^>]*>\s*(?:<br\s*/?>\s*)*{DASH}\s*</td>\s*</tr>\n?")),
    # Trailing "<br/> -----" inside an otherwise real paragraph or cell.
    ("trailing", re.compile(rf"\s*<br\s*/?>\s*{DASH}(?=\s*</(?:p|td|li|pre)>)")),
]

ELBOW_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("tr", re.compile(rf"[ \t]*<tr>\s*<td[^>]*>\s*{ELBOW}\s*</td>\s*</tr>\n?")),
    ("li", re.compile(rf"[ \t]*<li>\s*{ELBOW}\s*</li>\n?")),
    ("td", re.compile(rf"(<td[^>]*>)\s*{ELBOW}\s*(</td>)")),
]

PRE_BLOCK = re.compile(r"<pre\b.*?</pre>", re.DOTALL | re.IGNORECASE)
NBSP_RUN = re.compile(r"(?:&nbsp;|&#160;|&#xa0;|\u00a0){2,}")


def rule_nbsp_runs(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    out: list[str] = []
    last = 0
    for match in PRE_BLOCK.finditer(inner):
        segment, n = NBSP_RUN.subn(" ", inner[last : match.start()])
        hits["collapsed"] += n
        out.append(segment)
        out.append(match.group(0))
        last = match.end()
    segment, n = NBSP_RUN.subn(" ", inner[last:])
    hits["collapsed"] += n
    out.append(segment)
    return "".join(out), (hits if hits["collapsed"] else collections.Counter())


def _split_raw(source: str) -> tuple[str, str, str]:
    pre, _, rest = source.partition("{% raw %}")
    inner, _, post = rest.partition("{% endraw %}")
    return pre + "{% raw %}", inner, "{% endraw %}" + post


def _apply_patterns(inner: str, rules) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    for name, pattern in rules:
        replacement = r"\1\2" if pattern.groups == 2 else ""
        inner, n = pattern.subn(replacement, inner)
        if n:
            hits[name] += n
    return inner, hits


def rule_dash_rules(inner: str):
    return _apply_patterns(inner, DASH_RULES)


def rule_ascii_elbows(inner: str):
    return _apply_patterns(inner, ELBOW_RULES)


# A cell counts as blank only if it holds nothing but whitespace, non-breaking
# spaces and <br>. Anything else - text, an <img>, a link - keeps the row.
BLANK_CELL = r"(?:\s|&nbsp;|&#160;|&#xa0;|\u00a0|<br\s*/?>)*"
EMPTY_ROW_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("tr", re.compile(rf"[ \t]*<tr\b[^>]*>\s*(?:<t[dh]\b[^>]*>{BLANK_CELL}</t[dh]>\s*)+</tr>\n?")),
    ("thead/tbody", re.compile(r"[ \t]*<(thead|tbody)\b[^>]*>\s*</\1>\n?")),
    ("table", re.compile(r"[ \t]*<table\b[^>]*>\s*</table>\n?")),
    ("table-scroll", re.compile(r'[ \t]*<div class="table-scroll">\s*</div>\n?')),
]


def rule_empty_rows(inner: str) -> tuple[str, collections.Counter]:
    # Ordered: emptying rows can empty a tbody, which can empty a table, which
    # can empty its scroll wrapper. One pass per level, outermost last.
    return _apply_patterns(inner, EMPTY_ROW_RULES)


NESTED_IMG_ANCHOR = re.compile(
    r'<a class="img-full"[^>]*>\s*'
    r'(<a class="img-full"[^>]*>\s*<img\b[^>]*/?>\s*</a>)\s*'
    r"</a>"
)


def rule_unnest_links(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    # Some images were wrapped three or more deep, so peel to a fixed point.
    while True:
        inner, n = NESTED_IMG_ANCHOR.subn(r"\1", inner)
        if not n:
            break
        hits["unnested"] += n
    return inner, hits


# Verbatim from 9548, the only page that kept this as a table.
FN_KEY_ROWS: list[tuple[str, str, str]] = [
    ("(xx)", "TV Channel:",
     "By using &lt;- and +&gt; you can select the channels from 2 to 69."),
    ("COL", "Color Adjustment:",
     "By pressing and holding &lt;- or +&gt; you can change the color."),
    ("TNT", "TINT Adjustment:",
     "By pressing and holding &lt;- or +&gt; you can change the tint."),
    ("BRT", "Bright Adjustment:",
     "By pressing and holding &lt;- or +&gt; you can change the brightness."),
    ("CNT", "Contrast Adjustment:",
     "By pressing and holding &lt;- or +&gt; you can change the contrast."),
    ("---", "", "(No function) Reserved."),
    ("LO", "Auto Tune Sensitivity Selection:",
     "<strong>LO</strong>: Means the sensitivity of the TV is low. In this mode, "
     "the TV Tuner receives strong TV signals only. To set <strong>LO</strong>, press &lt;-."),
    ("HI", "Auto Tune Sensitivity Selection:",
     "<strong>HI</strong>: Means the sensitivity of the TV is high (factory default). "
     "In this mode, the TV Tuner receives weak and strong TV signals. "
     "To set <strong>HI</strong>, press +&gt;."),
    ("D3S", "Time On-Screen Message appears:",
     "D3S: On-screen Message appears for 3 seconds. To set D3S, press &lt;-."),
    ("DON", "Time On-Screen Message appears:",
     "DON: On-screen Message always appears. To set DON press +&gt;."),
]

# The flattened copy: one <p> opening with the run-together column headings.
FN_KEY_FLAT = re.compile(
    r"[ \t]*<p>\s*<strong>Message[\s\u00a0]+on[\s\u00a0]+Parameter\b.*?</p>\n?",
    re.S,
)
# Words in the flattened block are separated by non-breaking spaces on 5 of the
# 6 pages, so the confirming phrase has to be matched whitespace-insensitively.
FN_KEY_MARKER = re.compile(r"Auto[\s\u00a0]+Tune[\s\u00a0]+Sensitivity")


def _fn_key_table(indent: str) -> str:
    pad = indent + "  "
    out = [f'{indent}<div class="table-scroll">',
           f'{indent}<table class="data-table">',
           f"{pad}<thead>",
           f"{pad}  <tr>",
           f"{pad}    <th>Message on LCD</th>",
           f"{pad}    <th>Parameter</th>",
           f"{pad}  </tr>",
           f"{pad}</thead>",
           f"{pad}<tbody>"]
    for code, label, body in FN_KEY_ROWS:
        out.append(f"{pad}  <tr>")
        out.append(f"{pad}    <td>{code}</td>")
        if label:
            out.append(f"{pad}    <td>")
            out.append(f"{pad}      <strong>{label}</strong>")
            out.append(f"{pad}      <br />")
            out.append(f"{pad}      {body}")
            out.append(f"{pad}    </td>")
        else:
            out.append(f"{pad}    <td>{body}</td>")
        out.append(f"{pad}  </tr>")
    out += [f"{pad}</tbody>", f"{indent}</table>", f"{indent}</div>", ""]
    return "\n".join(out)


def rule_fn_key_table(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    while True:
        match = FN_KEY_FLAT.search(inner)
        # Guard: the block must be the TV Tuner listing, not any other table.
        if not match or not FN_KEY_MARKER.search(match.group(0)):
            break
        indent = re.match(r"[ \t]*", match.group(0)).group(0)
        inner = inner[: match.start()] + _fn_key_table(indent) + inner[match.end() :]
        hits["rebuilt"] += 1
    return inner, hits


# (number, lead-in actions, question, No-branch, Yes-branch). A step with no
# question is terminal. Numbers IBM only ever reaches by a branch (002, 005,
# 007, 009, 012, 015) are folded into the branch that reaches them, which is how
# the manual's flowchart actually reads.
FAX_STEPS: list[tuple[str, list[str], str, str, str]] = [
    ("001",
     ["Power-off the computer.",
      "Ensure that the modem is installed correctly.",
      "If the modem never worked in customer mode, ensure that all drivers are "
      "loaded correctly onto the computer.",
      "Ensure that the communication program is supported on the computer.",
      "Ensure that the public switch telephone network (PSTN) cable and the data "
      "access arrangement (DAA) cable, if installed, are connected correctly.",
      "@If you need to correct one of the above conditions, do so now, then continue.",
      "Power-on the system.",
      "Insert the IBM Data/FAX Modem diskette into the default diskette drive.",
      "If you are servicing a High Speed Internal Data/Fax Modem (Models FC3632 and "
      "FC3650), at the DOS prompt type <strong>IBMDIAG</strong>, then press Enter.",
      "If you are servicing a PCMCIA Data/FAX Modem (Models FC3634 and FC3635), at "
      "the DOS prompt type <strong>ESTDIAG</strong>, then press Enter.",
      "Follow the instructions on the screen. (If you need help, press F1.)"],
     "Did the diagnostic tests detect an error?",
     "the tests completed successfully; if you still suspect a problem, go to step 004 (step 002).",
     "continue to step 003."),
    ("003", ["@Go to the {SFI} for the computer you are servicing."], "", "", ""),
    ("004", ["Check the PSTN cable and the DAA cable, if installed, for continuity."],
     "Is the cable (or cables) good?",
     "replace the defective cable(s) (step 005).",
     "continue to step 006."),
    ("006", ["Have the customer transmit a call."],
     "Was the call transmitted successfully?",
     "go to step 011 (step 007).",
     "continue to step 008."),
    ("008", ["Have the customer receive an incoming call on the modem."],
     "Was the incoming call received?",
     "go to step 014 (step 009).",
     "continue to step 010."),
    ("010", ["@The diagnostic tests have completed successfully. If you still suspect a "
             "problem that is not software related, replace the External DAA, then "
             "replace the modem."], "", "", ""),
    ("011", ["Have the customer transmit a call at a lower speed."],
     "Was the call transmitted successfully?",
     "if installed, replace the external DAA; if you do not have one, or replacing it "
     "does not correct the problem, replace the modem (step 012).",
     "continue to step 013."),
    ("013", ["@Have the telephone line checked."], "", "", ""),
    ("014", ["Have the customer receive an incoming call on the modem at a lower speed."],
     "Was the incoming call received?",
     "if installed, replace the external DAA; if you do not have one, or replacing it "
     "does not correct the problem, replace the modem (step 015).",
     "continue to step 016."),
    ("016", ["@Have the telephone line checked."], "", "", ""),
]

SFI_LINK = '<a href="#symptom-to-fru-index">Symptom-to-FRU Index</a>'


def _fax_body(indent: str, sfi: bool) -> str:
    p2, p3, p4 = indent + "  ", indent + "    ", indent + "      "
    out = [f'{indent}<div class="callouts">',
           f'{p2}<p class="callout">',
           f"{p3}<strong>Note:</strong> PCMCIA cards can be inserted and removed "
           f"while the system is powered on.",
           f"{p2}</p>",
           f"{indent}</div>",
           f'{indent}<div class="page-body">',
           f'{p2}<div class="flowchart-steps">']
    for num, actions, question, no_branch, yes_branch in FAX_STEPS:
        out.append(f'{p3}<div class="flowchart-step">')
        out.append(f"{p4}<strong>{num}</strong>")
        bullets = [a for a in actions if not a.startswith("@")]
        if bullets:
            out.append(f"{p4}<ul>")
            out += [f"{p4}  <li>{a}</li>" for a in bullets]
            out.append(f"{p4}</ul>")
        for prose in [a[1:] for a in actions if a.startswith("@")]:
            text = prose.replace("{SFI}", SFI_LINK if sfi else "Symptom-to-FRU Index")
            out.append(f"{p4}<p>{text}</p>")
        if question:
            out.append(f'{p4}<p class="flowchart-question">{question}</p>')
            out.append(f'{p4}<p class="flowchart-branch">')
            out.append(f"{p4}  <strong>No</strong> &rarr; {no_branch}")
            out.append(f"{p4}  <strong>Yes</strong> &rarr; {yes_branch}")
            out.append(f"{p4}</p>")
        out.append(f"{p3}</div>")
    out += [f"{p2}</div>", f"{indent}</div>", ""]
    return "\n".join(out)


FAX_ARTICLE = re.compile(
    r'(<article\b[^>]*id="fax-modem-checkout"[^>]*>.*?</h3>\n'
    r'(?:[ \t]*<p class="mt-source">.*?</p>\n)?)'
    r"(.*?)"
    r"([ \t]*</article>)",
    re.S,
)


def rule_fax_modem(inner: str) -> tuple[str, collections.Counter]:
    match = FAX_ARTICLE.search(inner)
    if not match:
        return inner, collections.Counter()
    # Already rebuilt only if every step survived AND the branches are marked up.
    # 8554 uses .flowchart-step too, but as four prose blobs with 4 of 16 steps.
    done = ("<strong>016</strong>" in match.group(2)
            and 'class="flowchart-question"' in match.group(2))
    if done:
        return inner, collections.Counter()
    body = match.group(2)
    indent = re.match(r"[ \t]*", body).group(0) or "  "
    rebuilt = _fax_body(indent, 'id="symptom-to-fru-index"' in inner)
    inner = inner[: match.start(2)] + rebuilt + inner[match.end(2) :]
    return inner, collections.Counter({"rebuilt": 1})


SOURCE_NOTE = re.compile(r'[ \t]*<p class="mt-source-note">.*?</p>\n?', re.S)


def rule_source_note(inner: str) -> tuple[str, collections.Counter]:
    inner, n = SOURCE_NOTE.subn("", inner)
    return inner, collections.Counter({"removed": n} if n else {})


# Bounded so it cannot run from one table into the next: a lazy .*? between
# <table> and </thead> will happily backtrack across a whole live table.
TABLE_BLOCK = re.compile(r"<table\b[^>]*>(?:(?!<table\b).)*?</table>", re.S)
THEAD_BLOCK = re.compile(r"<thead\b[^>]*>(.*?)</thead>", re.S)
SCROLL_OPEN = re.compile(r'[ \t]*<div class="table-scroll">\n\Z')
SCROLL_CLOSE = re.compile(r'\A[ \t]*</div>\n')
CELLS = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.S)
# A lone header cell carrying a sentence is content, not a column name.
COLUMN_NAME = re.compile(
    r"^(signal|pin|fru|icons?|functions?|vdc|voltage|ground|v[ab]\d?|\+[\d.]+|[-\s]*)$", re.I)


def rule_dead_tables(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    out: list[str] = []
    pos = 0
    for match in TABLE_BLOCK.finditer(inner):
        block = match.group(0)
        head = THEAD_BLOCK.search(block)
        after_head = block[head.end():] if head else block
        if re.search(r"<tr\b", after_head):
            continue

        start = inner.rfind("\n", 0, match.start()) + 1
        end = inner.find("\n", match.end())
        end = len(inner) if end == -1 else end + 1
        # Take the table-scroll wrapper with it, or an empty <div> is left behind.
        if SCROLL_OPEN.search(inner[:start]) and SCROLL_CLOSE.match(inner[end:]):
            start = inner.rfind("\n", 0, start - 1) + 1
            end += inner[end:].index("\n") + 1

        raw = CELLS.findall(head.group(1)) if head else []
        cells = [re.sub(r"[\s\u00a0]+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in raw]
        out.append(inner[pos:start])
        # One cell of prose is the only surviving content - keep the words.
        if len(cells) == 1 and cells[0] and not COLUMN_NAME.match(cells[0]):
            indent = re.match(r"[ \t]*", inner[start:]).group(0)
            out.append(f"{indent}<p>{raw[0].strip()}</p>\n")
            hits["kept as text"] += 1
        else:
            hits["deleted"] += 1
        pos = end
    out.append(inner[pos:])
    return "".join(out), hits


TABLE_OPEN = re.compile(r'[ \t]*<table\b[^>]*\bclass="[^"]*\bdata-table\b[^"]*"[^>]*>')
TABLE_ANY = re.compile(r"<table\b[^>]*>|</table>", re.IGNORECASE)


def rule_wrap_tables(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    pos = 0
    while True:
        match = TABLE_OPEN.search(inner, pos)
        if not match:
            break
        line_start = inner.rfind("\n", 0, match.start()) + 1
        # Idempotent: leave tables that already sit in a scroll container.
        if 'class="table-scroll"' in inner[max(0, line_start - 120) : line_start]:
            pos = match.end()
            continue

        depth = 0
        end = None
        for tag in TABLE_ANY.finditer(inner, match.start()):
            depth += -1 if tag.group(0).startswith("</") else 1
            if depth == 0:
                end = tag.end()
                break
        if end is None:
            pos = match.end()
            continue

        indent = re.match(r"[ \t]*", inner[line_start:]).group(0)
        block = inner[match.start() : end]
        wrapped = f'{indent}<div class="table-scroll">\n{block}\n{indent}</div>'
        inner = inner[: match.start()] + wrapped + inner[end:]
        hits["wrapped"] += 1
        pos = match.start() + len(wrapped)
    return inner, hits


IMG_TAG = re.compile(r'<img\b[^>]*\bsrc="(?P<src>/static/images/parts/[^"]+)"[^>]*/?>')


def rule_link_images(inner: str) -> tuple[str, collections.Counter]:
    hits: collections.Counter = collections.Counter()
    out: list[str] = []
    pos = 0
    for match in IMG_TAG.finditer(inner):
        before = inner[max(0, match.start() - 220) : match.start()]
        # Skip icons inside <pre> alignment art and anything already linked.
        if "<a " in before and "</a>" not in before:
            continue
        if re.search(r"<pre\b(?:(?!</pre>).)*$", before, re.DOTALL):
            continue
        out.append(inner[pos : match.start()])
        out.append(
            f'<a class="img-full" href="{match.group("src")}" target="_blank" '
            f'rel="noopener">{match.group(0)}</a>'
        )
        hits["linked"] += 1
        pos = match.end()
    out.append(inner[pos:])
    return "".join(out), hits


RULES = {
    "dash-rules": rule_dash_rules,
    "ascii-elbows": rule_ascii_elbows,
    "nbsp-runs": rule_nbsp_runs,
    "empty-rows": rule_empty_rows,
    "unnest-links": rule_unnest_links,
    "fn-key-table": rule_fn_key_table,
    "fax-modem": rule_fax_modem,
    "source-note": rule_source_note,
    "dead-tables": rule_dead_tables,
    "wrap-tables": rule_wrap_tables,
    "link-images": rule_link_images,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rule", nargs="?", choices=sorted(RULES), help="which repair to run")
    parser.add_argument("--apply", action="store_true", help="write the changes")
    parser.add_argument("--list", action="store_true", help="list available rules")
    parser.add_argument("files", nargs="*", help="restrict to template basenames")
    args = parser.parse_args(argv)

    if args.list or not args.rule:
        for name in sorted(RULES):
            print(f"  {name}")
        return 0

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    fn = RULES[args.rule]
    grand: collections.Counter = collections.Counter()
    for path in paths:
        source = path.read_text(encoding="utf-8")
        pre, inner, post = _split_raw(source)
        new_inner, hits = fn(inner)
        if not hits:
            continue
        grand.update(hits)
        detail = ", ".join(f"{k}={v}" for k, v in sorted(hits.items()))
        print(f"  {path.name:12} {sum(hits.values()):4}  ({detail})")
        if args.apply:
            path.write_text(pre + new_inner + post, encoding="utf-8")

    total = sum(grand.values())
    print(f"\n{args.rule}: {total} occurrences" + ("" if args.apply else " (report only - pass --apply)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
