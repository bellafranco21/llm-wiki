"""Ask: question -> Gemma picks pages from the index -> answer from those pages AND from the matching passages of the
original documents (extracted text, with page numbers), so every fact can be cited as (document, p. N) + a short quote."""
import json
import re
import unicodedata

from common import parse_frontmatter, strip_fences

PICK_SYS = """Hai l'indice di un wiki di famiglia. Scegli al massimo 4 pagine utili per rispondere alla domanda.
Rispondi SOLO con JSON: {"pagine": ["percorso.md", ...]} usando i percorsi esatti dell'indice."""

ANSWER_SYS = """Rispondi alla domanda usando SOLO le pagine del wiki e gli estratti dei documenti originali forniti.
- Rispondi in {lang}, in modo completo ma chiaro: prima la risposta diretta, poi le spiegazioni utili
  (come è calcolato un importo, a quali condizioni vale, scadenze, differenze tra anni). Da 3 a 10 frasi.
- Dopo ogni importo, data o condizione importante metti la fonte con il codice dell'estratto, ad esempio [D1 p.2],
  e, quando c'è, una breve citazione testuale tra virgolette «…» presa dall'estratto (max 15 parole).
- Usa i codici [Dn p.N] SOLO come scritti negli estratti; se un dato viene solo dalle pagine del wiki, scrivi [wiki].
- Se i dati non contengono la risposta, dillo chiaramente: "Nel wiki non c'è questa informazione." Non indovinare.
- Cita importi e date esattamente come scritti. Testo semplice: niente markdown (niente ** o #); per elenchi usa "• "."""

_STOP = {"quanto", "quanti", "quale", "quali", "come", "dove", "quando", "della", "delle", "degli", "dello", "nella",
         "nelle", "sono", "abbiamo", "nostro", "nostra", "nostri", "questo", "questa", "anche", "fatto", "fare", "cosa",
         "perche", "secondo", "dalla", "dalle", "sulla", "sulle", "pour", "dans", "avec", "notre", "votre"}


def _norm(text):
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def _keywords(question):
    words = re.findall(r"[a-z0-9]+", _norm(question))
    return {w for w in words if (len(w) >= 4 and w not in _STOP) or w.isdigit()}


def _pages(text):
    """Extracted text split by the "[Pagina N]" markers written at ingest -> [(page number, text)]."""
    parts = re.split(r"^\[Pagina (\d+)\]\s*$", text, flags=re.M)
    if len(parts) == 1:
        return [(1, text)]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def excerpts(archive, sources, question, wiki_text="", max_chars=7000):
    """The passages of the original documents that best match the question (and the values in the wiki pages).
    -> (text for Gemma with codes [Dn p.N], {code: (source path, page)})"""
    keys = _keywords(question) | {w for w in re.findall(r"\d[\d .,]*\d|\d", wiki_text) if len(w) >= 3}
    scored, docs = [], {}
    for n, src in enumerate(sources, 1):
        f = archive.testo / (src.removeprefix("fonti/") + ".txt")
        if not f.exists():
            continue
        docs[n] = src
        for page, ptext in _pages(f.read_text(errors="replace")):
            for para in re.split(r"\n\s*\n|(?<=[.:;])\n", ptext):
                para = " ".join(para.split())
                if len(para) < 25:
                    continue
                low = _norm(para)
                score = sum(2 if k.isdigit() or any(c.isdigit() for c in k) else 1 for k in keys if k in low)
                if score:
                    scored.append((score, n, page, para[:700]))
    scored.sort(key=lambda x: -x[0])
    out, used, total = [], {}, 0
    for score, n, page, para in scored:
        if total + len(para) > max_chars:
            break
        code = f"D{n} p.{page}"
        used[code] = (docs[n], page)
        out.append(f"[{code}] {para}")
        total += len(para)
    names = "\n".join(f"D{n} = {docs[n].rsplit('/', 1)[-1]}" for n in sorted({int(c[1:].split()[0]) for c in used}))
    return (f"{names}\n\n" + "\n\n".join(out)) if out else "", used


def cite(answer, used):
    """[D1 p.2] -> (Avis_impot_2025.pdf, pag. 2); returns the answer and {source: sorted cited pages}."""
    cited = {}

    def repl(m):
        code = f"D{m.group(1)} p.{m.group(2)}"
        if code not in used:
            return ""
        src, page = used[code]
        cited.setdefault(src, set()).add(page)
        return f"({src.rsplit('/', 1)[-1]}, pag. {page})"
    text = re.sub(r"\[D(\d+)\s*p\.?\s*(\d+)\]", repl, answer)
    text = re.sub(r"\s*\[wiki\]", "", text)
    return text.strip(), {k: sorted(v) for k, v in cited.items()}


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
    sources = sources_of(archive, pages)
    extra, used = excerpts(archive, sources, question, context)
    prompt = f"PAGINE DEL WIKI:\n{context}\n\n" + (f"ESTRATTI DEI DOCUMENTI ORIGINALI:\n{extra}\n\n" if extra else "") + \
             f"DOMANDA: {question}"
    answer = llm.chat(ANSWER_SYS.format(lang=cfg.get("wiki_language", "italiano")), prompt, 1600)
    answer, cited = cite(answer, used)
    listed = [f"{s} (pag. {', '.join(map(str, cited[s]))})" if s in cited else s for s in sources]
    return answer, listed
