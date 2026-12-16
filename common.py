"""Shared helpers: config, paths, hashing, masking, chunking, index/log, links."""
import datetime as dt
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()

# Source sub-folders -> wiki topic page
TOPICS = {
    "tasse": ("tasse", "Tasse e imposte"),
    "assicurazioni/auto": ("assicurazione-auto", "Assicurazione auto"),
    "assicurazioni/casa": ("assicurazione-casa", "Assicurazione casa"),
    "assicurazioni/scolastica": ("assicurazione-scolastica", "Assicurazione scolastica ed extrascolastica"),
    "casa": ("casa", "Casa"),
    "auto": ("auto", "Auto"),
    "scuola": ("scuola", "Scuola"),
    "regali": ("regali", "Regali"),
    "telefonia": ("telefonia", "Telefonia"),
}
INBOX = "da-smistare"
SOURCE_DIRS = list(TOPICS) + [INBOX]
SUPPORTED = {".pdf", ".txt", ".md", ".docx", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic"}


def load_config():
    cfg = json.loads((ROOT / "config.json").read_text())
    if os.environ.get("WIKI_ARCHIVE"):          # tests / demo use a temporary archive
        cfg["archive_dir"] = os.environ["WIKI_ARCHIVE"]
    return cfg


class Archive:
    def __init__(self, base):
        self.base = Path(os.path.expanduser(base)).resolve()
        self.fonti = self.base / "fonti"
        self.testo = self.base / "testo"
        self.wiki = self.base / "wiki"
        self.wiki_fonti = self.wiki / "fonti"
        self.stato_file = self.base / ".stato.json"
        self.indice = self.wiki / "indice.md"
        self.registro = self.wiki / "registro.md"

    def init(self):
        for d in [self.fonti / s for s in SOURCE_DIRS] + [self.testo, self.wiki_fonti]:
            d.mkdir(parents=True, exist_ok=True)
        if not self.registro.exists():
            self.registro.write_text("# Registro\n\n")
        if not self.indice.exists():
            self.indice.write_text("# Indice\n\n_Nessuna pagina ancora._\n")
        os.chmod(self.base, 0o700)

    def exists(self):
        return self.fonti.is_dir() and self.wiki.is_dir()

    def sources(self):
        out = []
        for p in sorted(self.fonti.rglob("*")):
            if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith("."):
                out.append(p)
        return out

    def rel(self, p):
        return p.relative_to(self.fonti).as_posix()

    def load_stato(self):
        if self.stato_file.exists():
            return json.loads(self.stato_file.read_text())
        return {}

    def save_stato(self, stato):
        self.stato_file.write_text(json.dumps(stato, indent=2, ensure_ascii=False))

    def log(self, lines):
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.registro.open("a") as f:
            f.write(f"\n## {stamp}\n" + "".join(f"- {l}\n" for l in lines))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "documento"


def source_slug(rel_path):
    """fonti/assicurazioni/auto/Contrat 2026.pdf -> assicurazioni-auto-contrat-2026"""
    return slugify(rel_path.rsplit(".", 1)[0])


def topic_for(rel_path):
    folder = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
    for key in sorted(TOPICS, key=len, reverse=True):
        if folder == key or folder.startswith(key + "/"):
            return TOPICS[key]
    top = folder.split("/", 1)[0]
    if not top or top == INBOX:
        return None
    return slugify(top), top.replace("-", " ").replace("_", " ").capitalize()   # folders added by hand: own topic


# ---- masking of contract / policy / tax / account numbers ----------------------
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$|^\d{2}-\d{2}-\d{4}$")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
_LONG_ID = re.compile(r"(?<![\w./,])(?=[A-Za-z0-9-]*\d)[A-Za-z0-9][A-Za-z0-9-]{6,}[A-Za-z0-9](?![\w/])")
_SPACED_DIGITS = re.compile(r"(?<![\d,.])\d{2,4}(?: \d{2,4}){3,}(?![\d,.])")


def _mask_token(tok):
    clean = re.sub(r"[ -]", "", tok)
    return "••••" + clean[-4:]


def mask_numbers(text):
    """Keep only the last 4 characters of identifiers (policy, contract, tax, IBAN)."""
    text = _IBAN.sub(lambda m: _mask_token(m.group()), text)

    def long_id(m):
        tok = m.group()
        digits = sum(c.isdigit() for c in tok)
        if _DATE.match(tok) or digits < 6:
            return tok
        return _mask_token(tok)

    text = _LONG_ID.sub(long_id, text)
    text = _SPACED_DIGITS.sub(lambda m: _mask_token(m.group()), text)
    return text


# ---- chunking -----------------------------------------------------------------
def chunk_text(text, size):
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    chunks, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        while len(para) > size:                  # very long paragraph: hard split
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(para[:size])
            para = para[size:]
        if len(cur) + len(para) + 2 > size and cur:
            chunks.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        chunks.append(cur)
    return chunks


# ---- markdown pages -----------------------------------------------------------
def frontmatter(meta):
    lines = ["---"] + [f"{k}: {v}" for k, v in meta.items()] + ["---", ""]
    return "\n".join(lines)


def parse_frontmatter(text):
    meta = {}
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        for line in text[4:end].splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
    return meta


def strip_fences(text):
    text = text.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", text, re.S)
    return m.group(1).strip() if m else text


def first_line_description(page_text):
    meta = parse_frontmatter(page_text)
    if meta.get("descrizione"):
        return meta["descrizione"]
    for line in page_text.splitlines():
        s = line.strip()
        if s and not s.startswith(("#", "---")) and ":" not in s[:20]:
            return s[:120]
    return ""


def regenerate_index(archive):
    topics, sources = [], []
    for p in sorted(archive.wiki.glob("*.md")):
        if p.name in ("indice.md", "registro.md"):
            continue
        topics.append(f"- [{p.stem}]({p.name}) — {first_line_description(p.read_text())}")
    for p in sorted(archive.wiki_fonti.glob("*.md")):
        meta = parse_frontmatter(p.read_text())
        desc = " · ".join(x for x in (meta.get("tipo"), meta.get("emittente"), meta.get("data_documento")) if x)
        sources.append(f"- [{meta.get('titolo', p.stem)}](fonti/{p.name}) — {desc}")
    body = "# Indice\n\n## Argomenti\n\n" + ("\n".join(topics) or "_Nessuno._")
    body += "\n\n## Documenti\n\n" + ("\n".join(sources) or "_Nessuno._") + "\n"
    archive.indice.write_text(body)
    return len(topics), len(sources)


_LINK = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)")


def broken_links(archive):
    bad = []
    for p in archive.wiki.rglob("*.md"):
        for target in _LINK.findall(p.read_text()):
            if re.match(r"^[a-z]+:", target):
                continue
            if not (p.parent / target).resolve().exists():
                bad.append((p.relative_to(archive.wiki).as_posix(), target))
    return bad


def dir_size(path):
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file()) if Path(path).exists() else 0


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
