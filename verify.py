"""Automatic check after every ingest: every amount, number and date written by Gemma must appear in the document.

Done by code, not by the model: numbers and dates are normalised (1 234,56 / 1234.56 / 1.234,56 € → 1234.56;
15/09/2026, 15.09.2026, 15 septembre 2026, 15 settembre 2026 → 2026-09-15) and searched in the extracted text.
A line with a value that is not found is marked "⚠ da verificare" and counted: the Hub lists those pages.
"""
import re

MARK = "⚠ da verificare"
_MONTHS = {
    # it
    "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6, "luglio": 7, "agosto": 8,
    "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12,
    # fr
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "août": 8,
    "aout": 8, "septembre": 9, "octobre": 10, "décembre": 12, "decembre": 12,
    # en
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "december": 12,
}
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})\b")
_WORD_DATE = re.compile(r"\b(\d{1,2})(?:er|°|º)?\s+([A-Za-zÀ-ÿ]+)\.?\s+(\d{4})\b")
# numbers with optional thousands separators (space, NBSP, narrow NBSP, dot, comma, apostrophe) and decimals
_NUM = re.compile(r"(?<![\w•])(\d{1,3}(?:[   .,'’]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)(?![\w])")
_MASKED = re.compile(r"••••\w+")


def _num_value(tok):
    """'1 234,56' / '1.234,56' / '1,234.56' / '742,80' / '3,5' -> canonical string of the value ('1234.56', '3.5')."""
    t = re.sub(r"[   '’]", "", tok)
    if "," in t and "." in t:                                  # the last separator is the decimal one
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in t:
        head, _, tail = t.rpartition(",")
        thousands = t.count(",") > 1 or (len(tail) == 3 and len(head) <= 3)
        t = t.replace(",", "") if thousands else head.replace(",", "") + "." + tail
    elif t.count(".") == 1:
        head, _, tail = t.partition(".")
        if len(tail) == 3 and len(head) <= 3:                  # 1.234 = thousand (FR/IT style)
            t = head + tail
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _year(y):
    y = int(y)
    return y + 2000 if y < 100 else y


def dates_in(text):
    out = set()
    for y, m, d in _ISO.findall(text):
        out.add(f"{int(y):04d}-{int(m):02d}-{int(d):02d}")
    for d, m, y in _DMY.findall(text):
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
            out.add(f"{_year(y):04d}-{int(m):02d}-{int(d):02d}")
    for d, month, y in _WORD_DATE.findall(text):
        m = _MONTHS.get(month.lower())
        if m and 1 <= int(d) <= 31:
            out.add(f"{int(y):04d}-{m:02d}-{int(d):02d}")
    return out


def numbers_in(text):
    text = _MASKED.sub(" ", text)
    text = _ISO.sub(" ", text)
    return {v for v in (_num_value(t) for t in _NUM.findall(text)) if v is not None}


def _date_spans(line):
    return [m.span() for rx in (_ISO, _DMY, _WORD_DATE) for m in rx.finditer(line)]


def missing_in_line(line, doc_numbers, doc_dates):
    """Values of this line that are not in the document: dates first, then the other numbers."""
    clean = _MASKED.sub(" ", line)
    missing = [d for d in dates_in(clean) if d not in doc_dates]
    spans = _date_spans(clean)
    for m in _NUM.finditer(clean):
        if any(a <= m.start() < b for a, b in spans):          # part of a date: already checked
            continue
        v = _num_value(m.group())
        if v is None or v in doc_numbers:
            continue
        if v in ("0", "1") or (v.isdigit() and len(v) == 4 and 1990 <= int(v) <= 2100 and any(v in d for d in doc_dates)):
            continue                                            # "0 €", "1 rata", a year that is in a date of the doc
        missing.append(m.group())
    return missing


def check_page(markdown, *texts):
    """Mark every fact line with a value not found in the source text(s). -> (new markdown, number of flagged lines).
    Front matter, headings, links and lines already marked are left alone."""
    source = "\n".join(texts)
    doc_numbers, doc_dates = numbers_in(source), dates_in(source)
    lines = markdown.splitlines()
    front_end = -1
    if lines and lines[0].strip() == "---":
        front_end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), len(lines) - 1)
    out, flagged = [], 0
    for n, line in enumerate(lines):
        if n <= front_end or not line.lstrip().startswith(("-", "*", "|")) or MARK in line:
            out.append(line)
            continue
        body = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", line)          # links ("fonti/…md") are not facts
        miss = missing_in_line(body, doc_numbers, doc_dates)
        if miss:
            flagged += 1
            line = f"{line} {MARK} (non trovato nel documento: {', '.join(dict.fromkeys(miss))})"
        out.append(line)
    return "\n".join(out) + ("\n" if markdown.endswith("\n") else ""), flagged


def count_flags(markdown):
    return sum(1 for line in markdown.splitlines() if MARK in line)


def recheck_archive(archive, progress=print):
    """`wiki verifica`: check again every existing page (pages written before this control existed).
    Source pages against their own extracted text; topic pages against the texts of the sources they link."""
    import re as _re
    from common import parse_frontmatter

    def source_text(meta):
        rel = (meta.get("fonte") or "").removeprefix("fonti/")
        f = archive.testo / (rel + ".txt")
        return f.read_text(errors="replace") if rel and f.exists() else None

    total, pages = 0, 0
    for p in sorted(archive.wiki_fonti.glob("*.md")):
        text = source_text(parse_frontmatter(p.read_text()))
        if text is None:
            progress(f"Testo non trovato per fonti/{p.name}: rilancia l'ingest di quel documento")
            continue
        new, n = check_page(p.read_text(), text)
        if n:
            p.write_text(new)
            total, pages = total + n, pages + 1
    for p in sorted(archive.wiki.glob("*.md")):
        if p.name in ("indice.md", "registro.md"):
            continue
        texts = []
        for link in dict.fromkeys(_re.findall(r"\((fonti/[\w.-]+\.md)\)", p.read_text())):
            f = archive.wiki / link
            t = source_text(parse_frontmatter(f.read_text())) if f.exists() else None
            if t:
                texts.append(t)
        if not texts:
            continue
        new, n = check_page(p.read_text(), *texts)
        if n:
            p.write_text(new)
            total, pages = total + n, pages + 1
    progress(f"Verifica completata: {total} dati da verificare in {pages} pagine" if total else
             "Verifica completata: tutti i numeri e le date si trovano nei documenti ✓")
    if total:
        archive.log([f"verifica: {total} dati da verificare in {pages} pagine"])
    return total
