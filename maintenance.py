"""Home Hub → ⇪ Salva su GitHub: git add + commit + push of the CODE only (private repo "llm-wiki").
Anything that looks like personal data (the archive, extracted text, wiki pages), a secret or a database is refused
even if .gitignore were wrong. Modeled on Liste di famiglia and Funfi Finanze."""
import datetime as dt
import fnmatch
import os
import subprocess
from pathlib import Path

from common import ROOT, VERSION

GIT = "/usr/bin/git"
PRIVATE_DIRS = ("Archivio", "fonti", "testo", "wiki", ".venv", "config", "data", "logs")
PRIVATE_FILES = (".stato.json", "*.db", "*.sqlite*", "*.key", "*.pem", "*.crt", "*.log", ".env*", "*.enc", "*.tar.gz")
FIXTURES = "tests/fixtures/"          # invented test documents: the only PDFs allowed


def is_private(path):
    name = Path(path).name
    if path.split("/")[0] in PRIVATE_DIRS or any(fnmatch.fnmatch(name, pat) for pat in PRIVATE_FILES):
        return True
    return Path(path).suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png", ".heic", ".docx") and not path.startswith(FIXTURES)


def git_save():
    """-> {"ok": bool, "message": str}"""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0",
               PATH="/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "/usr/bin:/bin"))

    def git(*args, timeout=60):
        return subprocess.run([GIT, "-C", str(ROOT), *args], capture_output=True, text=True,
                              timeout=timeout, env=env, shell=False, stdin=subprocess.DEVNULL)

    def push():
        has_upstream = git("rev-parse", "--abbrev-ref", "@{u}").returncode == 0
        return git("push") if has_upstream else git("push", "-u", "origin", "HEAD")

    status = git("status", "--porcelain")
    if status.returncode != 0:
        return {"ok": False, "message": "git non risponde: " + status.stderr.strip()[:300]}
    if not status.stdout.strip():
        if not git("remote").stdout.strip():
            return {"ok": True, "message": "Niente da salvare (GitHub non è ancora collegato)"}
        ahead = git("rev-list", "--count", "@{u}..HEAD")
        if ahead.returncode != 0 or ahead.stdout.strip() not in ("", "0"):      # never pushed, or commits waiting
            p = push()
            if p.returncode != 0:
                return {"ok": False, "message": "Invio a GitHub non riuscito: " + p.stderr.strip()[-300:]}
            return {"ok": True, "message": "Inviati a GitHub i salvataggi in sospeso"}
        return {"ok": True, "message": "Niente da salvare: GitHub è già aggiornato"}
    git("add", "-A")
    staged = [f for f in git("diff", "--cached", "--name-only").stdout.splitlines() if f.strip()]
    private = [f for f in staged if is_private(f)]
    if private:
        git("reset", "-q")
        return {"ok": False, "message": "Bloccato per privacy: questi file sembrano dati personali e non vanno su GitHub: "
                + ", ".join(private[:5])}
    names = ", ".join(Path(f).name for f in staged[:4]) + (f" e altri {len(staged) - 4}" if len(staged) > 4 else "")
    commit = git("commit", "-q", "-m", f"v{VERSION} · update from hub {dt.datetime.now():%Y-%m-%d %H:%M}: {names}")
    if commit.returncode != 0:
        return {"ok": False, "message": "Commit non riuscito: " + (commit.stderr or commit.stdout).strip()[-300:]}
    if not git("remote").stdout.strip():
        return {"ok": True, "message": f"Salvato in locale: {len(staged)} file ({names}). GitHub non è ancora collegato"}
    p = push()
    if p.returncode != 0:
        return {"ok": False, "message": "Salvato in locale ma invio a GitHub non riuscito (riprova più tardi): "
                + p.stderr.strip()[-300:]}
    return {"ok": True, "message": f"Salvato su GitHub: {len(staged)} file ({names})"}
