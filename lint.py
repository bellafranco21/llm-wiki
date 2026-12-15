"""Lint: checks only, no automatic fixes. Works without the LLM."""
import datetime as dt
import re

from common import broken_links, sha256
from verify import count_flags

_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def deadlines(archive, today, horizon_days=60):
    past, soon = [], []
    for p in sorted(archive.wiki_fonti.glob("*.md")):
        text = p.read_text()
        m = re.search(r"## Scadenze\n(.*?)(\n## |\Z)", text, re.S)
        if not m:
            continue
        for line in m.group(1).splitlines():
            for d in dict.fromkeys(_ISO.findall(line)):
                try:
                    day = dt.date.fromisoformat(d)
                except ValueError:
                    continue
                item = (day, f"fonti/{p.name}", line.strip("- ").strip())
                if day < today and (today - day).days <= 365:
                    past.append(item)
                elif today <= day <= today + dt.timedelta(days=horizon_days):
                    soon.append(item)
    return past, soon


def run_lint(archive, progress=print, today=None):
    today = today or dt.date.today()
    stato = archive.load_stato()
    report = []

    pending = [archive.rel(s) for s in archive.sources()
               if stato.get(archive.rel(s), {}).get("sha256") != sha256(s)]
    report.append(f"Documenti da leggere (ingest): {len(pending)}")
    report += [f"  · {r}" for r in pending]

    past, soon = deadlines(archive, today)
    report.append(f"Scadenze nei prossimi 60 giorni: {len(soon)}")
    report += [f"  · {d} — {line} ({page})" for d, page, line in sorted(soon)]
    report.append(f"Scadenze passate (ultimi 12 mesi): {len(past)}")
    report += [f"  · {d} — {line} ({page})" for d, page, line in sorted(past)]

    conflicts = []
    for p in archive.wiki.rglob("*.md"):
        for line in p.read_text().splitlines():
            if "⚠ Conflitto" in line:
                conflicts.append(p.relative_to(archive.wiki).as_posix())
    report.append(f"Conflitti segnalati: {len(conflicts)}" + (f" ({', '.join(sorted(set(conflicts)))})" if conflicts else ""))

    to_check = sorted((p.relative_to(archive.wiki).as_posix(), count_flags(p.read_text()))
                      for p in archive.wiki.rglob("*.md") if p.name != "registro.md")
    to_check = [(page, n) for page, n in to_check if n]
    report.append(f"Dati da verificare (⚠ non trovati nel documento): {sum(n for _, n in to_check)}")
    report += [f"  · {page}: {n}" for page, n in to_check]

    no_source = [p.name for p in archive.wiki.glob("*.md")
                 if p.name not in ("indice.md", "registro.md") and "fonti/" not in p.read_text()]
    report.append(f"Pagine senza fonti: {len(no_source)}" + (f" ({', '.join(no_source)})" if no_source else ""))

    bad = broken_links(archive)
    report.append(f"Link rotti: {len(bad)}")
    report += [f"  · {page} → {target}" for page, target in bad]

    for line in report:
        progress(line)
    archive.log(["lint: " + "; ".join(l for l in report if not l.startswith("  ·"))])
    return {"to_check": to_check, "pending": pending, "soon": soon, "past": past, "conflicts": conflicts,
            "no_source": no_source, "broken": bad}
