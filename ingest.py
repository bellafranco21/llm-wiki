"""Ingest: new/changed sources -> extracted text -> source page + topic page (Gemma, local)."""
import datetime as dt
import json
import re

from common import (INBOX, TOPICS, chunk_text, frontmatter, mask_numbers, parse_frontmatter,
                    regenerate_index, sha256, source_slug, strip_fences, topic_for)
from extract import ExtractError, extract_text
from verify import check_page

RULES = """Regole assolute:
- Usa SOLO informazioni presenti nel testo fornito. Non inventare nulla. Se un dato manca scrivi "non indicato".
- Importi sempre con la valuta (es. 1 234,56 €). Date nel formato AAAA-MM-GG.
- Numeri di contratto, polizza, fiscali o conti: scrivi solo le ultime 4 cifre precedute da ••••.
- Se una parte è illeggibile o ambigua, mettila in "Da verificare".
- Scrivi in {lang}. Mantieni tra parentesi il termine originale quando aiuta (es. franchigia (franchise))."""

NOTES_SYS = "Sei un archivista preciso. Estrai fatti verificabili da un estratto di documento personale.\n" + RULES

SUMMARY_SYS = """Sei un archivista preciso. Scrivi la scheda di un documento personale per un wiki di famiglia.
""" + RULES + """
Rispondi SOLO con questo formato (markdown, nessun testo prima o dopo):
TITOLO: <titolo breve e chiaro>
TIPO: <tipo di documento, es. avviso d'imposta, contratto assicurazione auto>
EMITTENTE: <ente o azienda>
DATA_DOCUMENTO: <AAAA-MM-GG o non indicato>
PERIODO: <periodo coperto o non indicato>
DESCRIZIONE: <una frase>

## Fatti chiave
- ...

## Scadenze
- AAAA-MM-GG — ...   (oppure "- Nessuna scadenza indicata")

## Da verificare
- ...   (oppure "- Niente da segnalare")"""

TOPIC_SYS = """Sei il curatore di un wiki di famiglia. Aggiorni una pagina di argomento con le informazioni di una nuova scheda documento.
""" + RULES + """
- Mantieni TUTTE le informazioni già presenti, con la loro data e il loro link alla fonte.
- Aggiungi i nuovi fatti; ogni fatto termina con il link alla scheda, esattamente: ([fonte]({link})).
- Se un nuovo fatto contraddice uno esistente, tienili entrambi e scrivi una riga che inizia con "⚠ Conflitto:" con i due link.
- Struttura: titolo "# {title}", una riga di descrizione, poi sezioni "## Situazione attuale", "## Scadenze", "## Storico".
Rispondi SOLO con la pagina markdown completa."""

CLASSIFY_SYS = """Classifica un documento personale in uno di questi argomenti: {topics}.
Rispondi SOLO con JSON: {{"argomento": "<uno dei valori>", "motivo": "<breve>"}}. Se nessuno va bene usa "altro"."""


def _parse_summary(raw):
    raw = strip_fences(raw)
    meta, body_lines, in_body = {}, [], False
    for line in raw.splitlines():
        m = re.match(r"^(TITOLO|TIPO|EMITTENTE|DATA_DOCUMENTO|PERIODO|DESCRIZIONE):\s*(.*)$", line.strip())
        if m and not in_body:
            meta[m.group(1).lower()] = m.group(2).strip()
        elif line.startswith("## ") or in_body:
            in_body = True
            body_lines.append(line)
    body = "\n".join(body_lines).strip() or raw
    return meta, body


def _notes(llm, text, lang, size, progress):
    chunks = chunk_text(text, size)
    if len(chunks) <= 1:
        return text
    notes = []
    for i, c in enumerate(chunks, 1):
        progress(f"Lettura parte {i}/{len(chunks)}")
        notes.append(llm.chat(NOTES_SYS.format(lang=lang),
                              f"Estratto {i} di {len(chunks)}. Elenca i fatti in punti.\n\n{c}", 1200))
    return "\n\n".join(notes)


def ingest_one(archive, llm, cfg, src, progress):
    rel = archive.rel(src)
    lang = cfg.get("wiki_language", "italiano")
    slug = source_slug(rel)
    text, method = extract_text(src, progress)
    txt_path = archive.testo / (rel + ".txt")
    txt_path.parent.mkdir(parents=True, exist_ok=True)
    txt_path.write_text(text)

    material = _notes(llm, text, lang, int(cfg.get("chunk_chars", 6000)), progress)
    progress("Scrittura scheda documento")
    raw = llm.chat(SUMMARY_SYS.format(lang=lang), f"Documento: {src.name}\n\n{material}", 2000)
    meta, body = _parse_summary(raw)

    topic = topic_for(rel)
    proposal = None
    if topic is None:   # da-smistare: Gemma proposes, file is not moved
        choices = [t[0] for t in TOPICS.values()]
        ans = strip_fences(llm.chat(CLASSIFY_SYS.format(topics=", ".join(choices)),
                                    f"{meta.get('titolo', '')}\n{meta.get('tipo', '')}\n\n{body[:3000]}", 200))
        try:
            proposal = json.loads(re.search(r"\{.*\}", ans, re.S).group())
        except Exception:
            proposal = {"argomento": "altro", "motivo": "risposta non leggibile"}

    page_meta = {
        "titolo": mask_numbers(meta.get("titolo") or src.stem),
        "tipo": meta.get("tipo", "non indicato"),
        "emittente": meta.get("emittente", "non indicato"),
        "data_documento": meta.get("data_documento", "non indicato"),
        "periodo": meta.get("periodo", "non indicato"),
        "descrizione": mask_numbers(meta.get("descrizione", "")),
        "argomento": topic[0] if topic else f"da smistare (proposta: {proposal['argomento']})",
        "fonte": f"fonti/{rel}",
        "estrazione": method,
        "aggiornato": dt.date.today().isoformat(),
    }
    page = frontmatter(page_meta) + f"# {page_meta['titolo']}\n\n"
    page += f"Documento originale: [{src.name}](../../fonti/{rel.replace(' ', '%20')})\n\n"
    page += mask_numbers(body) + "\n"
    page, flags = check_page(page, text)                  # every amount/date must be in the document (code, not AI)
    (archive.wiki_fonti / f"{slug}.md").write_text(page)
    log = [f"`{rel}` → scheda `fonti/{slug}.md` ({method})"]
    if flags:
        log.append(f"⚠ {flags} dati da verificare nella scheda `fonti/{slug}.md`")
        progress(f"⚠ {flags} dati da verificare nella scheda fonti/{slug}.md")

    if topic:
        topic_slug, title = topic
        tpath = archive.wiki / f"{topic_slug}.md"
        current = tpath.read_text() if tpath.exists() else f"# {title}\n\n(pagina nuova)\n"
        progress(f"Aggiornamento pagina {topic_slug}.md")
        link = f"fonti/{slug}.md"
        updated = llm.chat(TOPIC_SYS.format(lang=lang, title=title, link=link),
                           f"PAGINA ATTUALE:\n{current}\n\nNUOVA SCHEDA ({link}):\n{page}", 3000)
        updated = mask_numbers(strip_fences(updated))
        updated, tflags = check_page(updated, text, current)     # new values must come from this document or the page
        if tflags:
            log.append(f"⚠ {tflags} dati da verificare in `{topic_slug}.md`")
            progress(f"⚠ {tflags} dati da verificare in {topic_slug}.md")
        if link not in updated:   # guarantee traceability even if Gemma forgot the link
            updated += f"\n\nFonti: [{page_meta['titolo']}]({link})\n"
        tpath.write_text(updated.rstrip() + "\n")
        log.append(f"pagina aggiornata `{topic_slug}.md`")
        progress(f"Pagina aggiornata: {topic_slug}.md")
    else:
        log.append(f"in {INBOX}: proposta argomento «{proposal['argomento']}» ({proposal.get('motivo', '')}) — file non spostato")
    return log


def run_ingest(archive, llm, cfg, progress=print):
    archive.init()                                  # creates any folder added in a newer version (idempotent)
    stato = archive.load_stato()
    todo = []
    for src in archive.sources():
        rel = archive.rel(src)
        h = sha256(src)
        if stato.get(rel, {}).get("sha256") != h:
            todo.append((src, rel, h))
    if not todo:
        progress("Nessun documento nuovo o modificato.")
        return 0, 0
    progress(f"{len(todo)} documenti nuovi o modificati trovati")
    ok = errors = 0
    for n, (src, rel, h) in enumerate(todo, 1):
        progress(f"[{n}/{len(todo)}] {rel}")
        try:
            lines = ingest_one(archive, llm, cfg, src, progress)
            stato[rel] = {"sha256": h, "ingest": dt.datetime.now().isoformat(timespec="seconds")}
            archive.save_stato(stato)
            archive.log(lines)
            ok += 1
        except ExtractError as e:
            errors += 1
            progress(f"Errore su {rel}: {e}")
            archive.log([f"ERRORE `{rel}`: {e}"])
        except Exception as e:  # LLM errors stop the run: next documents would fail too
            errors += 1
            progress(f"Errore su {rel}: {e}")
            archive.log([f"ERRORE `{rel}`: {e}"])
            if e.__class__.__name__ == "LLMError":
                break
    topics, sources = regenerate_index(archive)
    progress(f"Fatto: {ok} documenti letti, {errors} errori. Wiki: {topics} argomenti, {sources} schede.")
    return ok, errors
