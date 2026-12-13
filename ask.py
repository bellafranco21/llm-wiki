"""Ask: question -> Gemma picks pages from the index -> answer only from those pages."""
import json
import re

from common import parse_frontmatter, strip_fences

PICK_SYS = """Hai l'indice di un wiki di famiglia. Scegli al massimo 4 pagine utili per rispondere alla domanda.
Rispondi SOLO con JSON: {"pagine": ["percorso.md", ...]} usando i percorsi esatti dell'indice."""

ANSWER_SYS = """Rispondi alla domanda usando SOLO le pagine del wiki fornite.
- Rispondi in {lang}, in modo breve e diretto.
- Se le pagine non contengono la risposta, dillo chiaramente: "Nel wiki non c'è questa informazione." Non indovinare.
- Cita importi e date esattamente come scritti nelle pagine."""


def pick_pages(archive, llm, question):
    index = archive.indice.read_text()
    raw = strip_fences(llm.chat(PICK_SYS, f"INDICE:\n{index}\n\nDOMANDA: {question}", 300))
    try:
        pages = json.loads(re.search(r"\{.*\}", raw, re.S).group())["pagine"]
    except Exception:
        pages = re.findall(r"[\w./-]+\.md", raw)
    valid = []
    for p in pages:
        path = (archive.wiki / p).resolve()
        if path.is_file() and archive.wiki.resolve() in path.parents and path not in valid:
            valid.append(path)
    return valid[:4]


def sources_of(archive, pages):
    out = []
    for p in pages:
        text = p.read_text()
        meta = parse_frontmatter(text)
        if meta.get("fonte"):
            out.append(meta["fonte"])
        for link in re.findall(r"\((fonti/[\w.-]+\.md)\)", text):
            f = archive.wiki / link
            if f.exists():
                src = parse_frontmatter(f.read_text()).get("fonte")
                if src:
                    out.append(src)
    return list(dict.fromkeys(out))


def ask(archive, llm, cfg, question, progress=print):
    if not archive.indice.exists() or "## Documenti" not in archive.indice.read_text():
        return "Il wiki è vuoto: aggiungi documenti in fonti/ e lancia prima `ingest`.", []
    pages = pick_pages(archive, llm, question)
    if not pages:
        return "Nel wiki non ho trovato pagine pertinenti a questa domanda.", []
    progress("Pagine consultate: " + ", ".join(p.relative_to(archive.wiki).as_posix() for p in pages))
    context = "\n\n".join(f"=== {p.relative_to(archive.wiki).as_posix()} ===\n{p.read_text()}" for p in pages)
    answer = llm.chat(ANSWER_SYS.format(lang=cfg.get("wiki_language", "italiano")),
                      f"PAGINE:\n{context}\n\nDOMANDA: {question}", 1000)
    return answer, sources_of(archive, pages)
