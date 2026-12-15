"""Backups of the Wiki Family archive (~/Archivio: original documents, extracted text, wiki pages).

Same system as Liste di famiglia (copied from it), run by the Home Hub:
LOCAL (every night, automatic; also "Backup ora"): ~/Archivio packed in ~/Backups/llm-wiki/ (folder 700, files 600).
The last KEEP_LOCAL copies are kept. Time Machine copies that folder too.

ONEDRIVE (every 24 h once connected; also "Backup ora"): the same archive, encrypted on the Mac with AES-256
(openssl, PBKDF2 key from the password in the macOS Keychain) and verified by decrypting it; only the encrypted file
leaves the Mac. Same Microsoft app registration as Funfi Finanze (Files.ReadWrite.AppFolder), own subfolder "llm-wiki",
own login (Hub → 📂 Archivio → Collega OneDrive). Password: the one of Liste di famiglia's backup (Keychain item
family-lists / family-lists-backup), unless an own item llm-wiki / llm-wiki-backup exists.

Restore:
    local:    tar xzf ~/Backups/llm-wiki/llm-wiki_YYYYMMDD_HHMMSS.tar.gz -C ~        (recreates ~/Archivio)
    OneDrive: openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -in FILE.tar.gz.enc -out backup.tar.gz
              tar xzf backup.tar.gz -C ~
"""
import datetime
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from common import ROOT, Archive, load_config

LOCAL_DIR = Path(os.environ.get("WIKI_BACKUP_DIR") or Path.home() / "Backups" / "llm-wiki")
CONFIG = Path(os.environ.get("WIKI_CONFIG_DIR") or ROOT / "config")     # token and state: never in git, never in a backup
KEEP_LOCAL = 30
KEEP_CLOUD = 30
CLOUD_EVERY_HOURS = 24
NIGHT_FROM_HOUR = 2                     # the nightly local backup runs after 02:00
CLIENT_ID = "6a338866-ce87-4c56-a956-1cb6229db575"    # Funfi's public app registration (no secret)
SCOPE = "Files.ReadWrite.AppFolder offline_access"
AUTH = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
APPROOT = "https://graph.microsoft.com/v1.0/me/drive/special/approot"
FOLDER = "llm-wiki"                     # own subfolder inside the app folder
KEYCHAINS = (("llm-wiki", "llm-wiki-backup"), ("family-lists", "family-lists-backup"))   # own item first, else Liste's
SKIP = (".DS_Store",)
PREFIX = "llm-wiki_"
LOCK = threading.Lock()
_login = {}


def token_file():
    return CONFIG / "onedrive_token.json"               # refresh token: stays on the Mac, never in a backup


def state_file():
    return CONFIG / "backup_state.json"


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.chmod(path, 0o600)


def _update_state(**kw):
    state = _read(state_file(), {})
    state.update(kw)
    _write_private(state_file(), state)
    return state


# ---------------------------------------------------------------- the archive
def archive_dir():
    return Archive(load_config()["archive_dir"]).base


def _archive(workdir):
    """tar.gz of ~/Archivio (arcname "Archivio/…"), files only, no symlinks."""
    base = archive_dir()
    if not (base / "fonti").is_dir():
        raise RuntimeError(f"Archivio non trovato in {base}")
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(workdir) / f"{PREFIX}{stamp}.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        tar.add(base, arcname=base.name,
                filter=lambda ti: None if ti.issym() or ti.islnk() or Path(ti.name).name in SKIP else ti)
    return out


# ---------------------------------------------------------------- local
def local_list():
    if not LOCAL_DIR.exists():
        return []
    return sorted(LOCAL_DIR.glob(f"{PREFIX}*.tar.gz"))


def run_local():
    """-> {"ok", "message", "file"}. Kept: the last KEEP_LOCAL copies."""
    try:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(LOCAL_DIR, 0o700)
        with tempfile.TemporaryDirectory() as tmp:
            arc = _archive(tmp)
            with tarfile.open(arc) as t:                # readable back
                names = t.getnames()
            if not any("/fonti" in n for n in names):
                raise RuntimeError("Backup senza la cartella fonti: annullato")
            final = LOCAL_DIR / arc.name
            shutil.move(str(arc), str(final))
            os.chmod(final, 0o600)
        old = local_list()[:-KEEP_LOCAL]
        for f in old:
            f.unlink()
        _update_state(local_last=_now(), local_file=final.name, local_bytes=final.stat().st_size, local_error="")
        return {"ok": True, "message": f"Backup locale fatto: {final.name}", "file": final.name}
    except Exception as error:
        _update_state(local_error=str(error)[:300], local_try=_now())
        return {"ok": False, "message": f"Backup locale non riuscito: {error}"[:300]}


# ---------------------------------------------------------------- OneDrive
def _http(url, data=None, headers=None, method=None, timeout=60):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"error": raw.decode("utf-8", "replace")[:300]}


def _password():
    for account, service in KEYCHAINS:
        try:
            run = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", account, "-s", service, "-w"],
                                 capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if run.returncode == 0 and run.stdout.strip():
            return run.stdout.rstrip("\n")
    return None


def login_start():
    """Microsoft login (device code): the page shows the code to type at the verification address."""
    status, d = _http(f"{AUTH}/devicecode", {"client_id": CLIENT_ID, "scope": SCOPE})
    if status != 200:
        return {"ok": False, "message": "Collegamento a OneDrive non avviato: " + str(d.get("error_description") or d.get("error") or status)[:200]}
    _login.clear()
    _login.update(state="waiting", code=d["user_code"], url=d["verification_uri"], until=time.time() + int(d.get("expires_in", 900)))
    threading.Thread(target=_login_poll, args=(d["device_code"], int(d.get("interval", 5))), daemon=True).start()
    return {"ok": True, "code": d["user_code"], "url": d["verification_uri"]}


def _login_poll(device_code, interval):
    while time.time() < _login.get("until", 0):
        time.sleep(interval)
        status, d = _http(f"{AUTH}/token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                             "client_id": CLIENT_ID, "device_code": device_code})
        if status == 200:
            _write_private(token_file(), {"refresh_token": d["refresh_token"], "connected": _now()})
            _login.update(state="connected")
            return
        error = d.get("error", "")
        if error == "slow_down":
            interval += 5
        elif error != "authorization_pending":
            _login.update(state="error", error=str(d.get("error_description", error))[:200])
            return
    _login.update(state="expired")


def _access_token():
    tok = _read(token_file(), {})
    if not tok.get("refresh_token"):
        raise RuntimeError("OneDrive non collegato")
    status, d = _http(f"{AUTH}/token", {"grant_type": "refresh_token", "client_id": CLIENT_ID,
                                         "refresh_token": tok["refresh_token"], "scope": SCOPE})
    if status != 200:
        raise RuntimeError("Accesso a OneDrive scaduto o revocato: ricollega OneDrive")
    if d.get("refresh_token"):                          # Microsoft rotates refresh tokens
        _write_private(token_file(), dict(tok, refresh_token=d["refresh_token"]))
    return d["access_token"]


def encrypt(plain, password, workdir):
    """AES-256 with openssl (password from the environment, never on the command line), verified by decrypting."""
    enc = Path(workdir) / (Path(plain).name + ".enc")
    env = dict(os.environ, WIKI_BACKUP_PW=password)
    args = ["-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256", "-pass", "env:WIKI_BACKUP_PW"]
    run = subprocess.run(["/usr/bin/openssl", "enc", "-salt", *args, "-in", str(plain), "-out", str(enc)],
                         env=env, capture_output=True, text=True)
    if run.returncode != 0:
        raise RuntimeError("Cifratura non riuscita")
    check = Path(workdir) / "check.bin"
    run = subprocess.run(["/usr/bin/openssl", "enc", "-d", *args, "-in", str(enc), "-out", str(check)],
                         env=env, capture_output=True, text=True)
    if run.returncode != 0 or check.read_bytes() != Path(plain).read_bytes():
        raise RuntimeError("Verifica della cifratura non riuscita: backup non inviato")
    check.unlink()
    return enc


def _folder_url():
    return f"{APPROOT}:/{FOLDER}"


def _upload(token, path):
    auth = {"Authorization": f"Bearer {token}"}
    status, d = _http(APPROOT, headers=auth)            # creates the app folder the first time
    if status != 200:
        raise RuntimeError(f"Cartella dell'app su OneDrive non disponibile (HTTP {status})")
    name = urllib.parse.quote(path.name)
    size = path.stat().st_size
    if size < 4 * 1024 * 1024:
        status, d = _http(f"{_folder_url()}/{name}:/content", path.read_bytes(),
                          dict(auth, **{"Content-Type": "application/octet-stream"}), "PUT", timeout=300)
        if status not in (200, 201):
            raise RuntimeError(f"Caricamento non riuscito (HTTP {status})")
        return
    status, d = _http(f"{_folder_url()}/{name}:/createUploadSession",
                      json.dumps({"item": {"@microsoft.graph.conflictBehavior": "replace"}}).encode(),
                      dict(auth, **{"Content-Type": "application/json"}), "POST")
    if status != 200:
        raise RuntimeError(f"Sessione di caricamento non creata (HTTP {status})")
    url, chunk = d["uploadUrl"], 320 * 1024 * 16
    with open(path, "rb") as f:
        start = 0
        while start < size:
            part = f.read(chunk)
            end = start + len(part) - 1
            status, _ = _http(url, part, {"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(len(part))},
                              "PUT", timeout=300)
            if status not in (200, 201, 202):
                raise RuntimeError(f"Caricamento interrotto (HTTP {status})")
            start = end + 1


def _prune(token):
    """Only inside our own subfolder, only our own files."""
    status, d = _http(f"{_folder_url()}:/children?$select=name,id&$top=200", headers={"Authorization": f"Bearer {token}"})
    if status != 200:
        return 0
    ours = sorted((x for x in d.get("value", []) if x.get("name", "").startswith(PREFIX) and x["name"].endswith(".tar.gz.enc")),
                  key=lambda x: x["name"])
    old = ours[:-KEEP_CLOUD]
    for item in old:
        _http(f"https://graph.microsoft.com/v1.0/me/drive/items/{item['id']}", headers={"Authorization": f"Bearer {token}"},
              method="DELETE")
    return len(old)


def run_cloud():
    if not LOCK.acquire(blocking=False):
        return {"ok": False, "message": "Backup già in corso"}
    try:
        password = _password()
        if not password:
            raise RuntimeError("Password del backup non trovata nel Portachiavi: vedi le istruzioni (comando security)")
        token = _access_token()
        with tempfile.TemporaryDirectory() as tmp:
            enc = encrypt(_archive(tmp), password, tmp)
            _upload(token, enc)
            removed = _prune(token)
            _update_state(cloud_last=_now(), cloud_file=enc.name, cloud_bytes=enc.stat().st_size, cloud_error="",
                          cloud_removed=removed)
        return {"ok": True, "message": f"Backup cifrato caricato su OneDrive: {enc.name}"}
    except Exception as error:
        _update_state(cloud_error=str(error)[:300], cloud_try=_now())
        return {"ok": False, "message": f"Backup su OneDrive non riuscito: {error}"[:300]}
    finally:
        LOCK.release()


# ---------------------------------------------------------------- status and schedule
def status():
    st = _read(state_file(), {})
    files = local_list()
    return {"local": {"folder": str(LOCAL_DIR).replace(str(Path.home()), "~"), "copies": len(files), "keep": KEEP_LOCAL,
                      "last": st.get("local_last"), "file": st.get("local_file"), "bytes": st.get("local_bytes"),
                      "error": st.get("local_error", "")},
            "cloud": {"connected": bool(_read(token_file(), {}).get("refresh_token")), "password": bool(_password()),
                      "login": {k: v for k, v in _login.items() if k != "until"}, "last": st.get("cloud_last"),
                      "file": st.get("cloud_file"), "bytes": st.get("cloud_bytes"), "error": st.get("cloud_error", ""),
                      "keep": KEEP_CLOUD, "every_hours": CLOUD_EVERY_HOURS, "folder": f"OneDrive › App › Family Finance Backup › {FOLDER}"},
            "archive": str(archive_dir()).replace(str(Path.home()), "~")}


def _age_hours(iso):
    if not iso:
        return 1e9
    return (datetime.datetime.now() - datetime.datetime.fromisoformat(iso)).total_seconds() / 3600


def due_local(state, now=None):
    """Once a night: after NIGHT_FROM_HOUR, if today's copy is not done yet (or the last one is older than 26 h)."""
    now = now or datetime.datetime.now()
    last = state.get("local_last")
    if not last:
        return True
    last_dt = datetime.datetime.fromisoformat(last)
    done_tonight = last_dt.date() == now.date() and last_dt.hour >= NIGHT_FROM_HOUR
    return (now.hour >= NIGHT_FROM_HOUR and not done_tonight) or (now - last_dt).total_seconds() > 26 * 3600


def run_due():
    """`wiki backup auto` (the Home Hub calls it every 15 minutes): does only what is due. -> list of messages."""
    out = []
    st = _read(state_file(), {})
    if due_local(st) and _age_hours(st.get("local_try")) > 1:
        out.append(run_local()["message"])
    cloud = status()["cloud"]
    if cloud["connected"] and cloud["password"] and _age_hours(st.get("cloud_last")) >= CLOUD_EVERY_HOURS \
            and _age_hours(st.get("cloud_try")) > 6:
        out.append(run_cloud()["message"])
    return out


def login_blocking():
    """`wiki backup login`: prints the code as one JSON line, then waits (up to 15 min) for the Microsoft login."""
    r = login_start()
    print(json.dumps(r, ensure_ascii=False), flush=True)
    if not r.get("ok"):
        return 1
    while _login.get("state") == "waiting":
        time.sleep(2)
    print(json.dumps({"state": _login.get("state"), "error": _login.get("error", "")}, ensure_ascii=False), flush=True)
    return 0 if _login.get("state") == "connected" else 1
