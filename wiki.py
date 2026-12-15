#!/usr/bin/env python3
"""LLM Wiki — local personal wiki (Karpathy pattern) on the Mac mini.

Commands: init | ingest | ask "domanda" | lint | status
"""
import argparse
import sys

from common import VERSION, Archive, dir_size, human, load_config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wiki", description=f"LLM Wiki v{VERSION} — tutto locale")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="crea le cartelle dell'archivio")
    sub.add_parser("ingest", help="legge i documenti nuovi o modificati e aggiorna il wiki")
    a = sub.add_parser("ask", help="fai una domanda al wiki")
    a.add_argument("domanda", nargs="+")
    sub.add_parser("lint", help="controlli: scadenze, conflitti, link, documenti non letti")
    sub.add_parser("status", help="stato e spazio occupato")
    b = sub.add_parser("backup", help="backup dell'archivio: ora | auto | login | stato")
    b.add_argument("azione", choices=["ora", "auto", "login", "stato"])
    b.add_argument("--json", action="store_true")
    sub.add_parser("verifica", help="ricontrolla numeri e date di tutte le pagine contro i documenti (senza AI)")
    sub.add_parser("prova", help="prova completa con Gemma su 3 documenti finti (non tocca l'archivio)")
    args = ap.parse_args(argv)

    if args.cmd == "prova":
        import os, subprocess
        print("Prova con documenti finti in una cartella temporanea (qualche minuto)…")
        env = dict(os.environ, WIKI_E2E="1")
        return subprocess.call([sys.executable, "-m", "unittest", "-v", "test_wiki.TestEndToEnd"],
                               cwd=str(__import__("pathlib").Path(__file__).parent / "tests"), env=env)

    cfg = load_config()
    archive = Archive(cfg["archive_dir"])

    if args.cmd == "init":
        archive.init()
        print(f"Archivio pronto in {archive.base}")
        return 0
    if not archive.exists():
        print(f"Archivio non trovato in {archive.base}: lancia prima `wiki init`.")
        return 1

    if args.cmd == "status":
        stato = archive.load_stato()
        srcs = archive.sources()
        pages = [p for p in archive.wiki.rglob("*.md") if p.name not in ("indice.md", "registro.md")]
        last = max((v.get("ingest", "") for v in stato.values()), default="mai")
        print(f"LLM Wiki v{VERSION} — {archive.base}")
        print(f"Documenti in fonti/: {len(srcs)} (letti: {sum(1 for s in srcs if archive.rel(s) in stato)})")
        print(f"Pagine wiki: {len(pages)} · ultimo ingest: {last or 'mai'}")
        from verify import count_flags
        flags = sum(count_flags(p.read_text()) for p in pages)
        print(f"Dati da verificare (⚠): {flags}" + (" — vedi `wiki lint`" if flags else ""))
        print(f"Spazio: fonti {human(dir_size(archive.fonti))} · testo {human(dir_size(archive.testo))} · wiki {human(dir_size(archive.wiki))}")
        return 0
    if args.cmd == "backup":
        import json as _json
        import backup
        if args.azione == "login":
            return backup.login_blocking()
        if args.azione == "stato":
            st = backup.status()
            print(_json.dumps(st, ensure_ascii=False) if args.json else
                  f"Locale: {st['local']['copies']} copie, ultima {st['local']['last'] or 'mai'} {st['local']['error']}\n"
                  f"OneDrive: {'collegato' if st['cloud']['connected'] else 'non collegato'}, ultima {st['cloud']['last'] or 'mai'} {st['cloud']['error']}")
            return 0
        msgs = backup.run_due() if args.azione == "auto" else \
            [backup.run_local()["message"]] + ([backup.run_cloud()["message"]] if backup.status()["cloud"]["connected"] else [])
        for m in msgs:
            print(m)
        return 1 if any("non riuscito" in m for m in msgs) else 0
    if args.cmd == "verifica":
        from verify import recheck_archive
        recheck_archive(archive)
        return 0
    if args.cmd == "lint":
        from lint import run_lint
        run_lint(archive)
        return 0

    from llm import LLMError, LocalLLM
    try:
        llm = LocalLLM(cfg)
        if args.cmd == "ingest":
            from ingest import run_ingest
            _, errors = run_ingest(archive, llm, cfg)
            return 1 if errors else 0
        if args.cmd == "ask":
            from ask import ask
            answer, sources = ask(archive, llm, cfg, " ".join(args.domanda))
            print("\n" + answer)
            if sources:
                print("\nFonti:")
                for s in sources:
                    print(f"  · {s}")
            return 0
    except LLMError as e:
        print(f"Errore: {e}")
        return 2
    except KeyboardInterrupt:
        print("\nInterrotto.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
