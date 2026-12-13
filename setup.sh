#!/bin/bash
# One-time setup on the Mac mini: virtualenv, packages, archive folders, tests.
set -e
cd "$(dirname "$0")"
echo "1/4 Ambiente Python…"
[ -d .venv ] || python3 -m venv .venv
echo "2/4 Pacchetti (pypdf, OCR di macOS, docx)…"
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
echo "3/4 Cartelle dell'archivio…"
.venv/bin/python wiki.py init
echo "4/4 Test…"
.venv/bin/python -m unittest discover -s tests -q
chmod +x wiki
grep -q "alias wiki=" ~/.zshrc 2>/dev/null || echo "alias wiki='$PWD/wiki'" >> ~/.zshrc
echo ""
echo "Pronto. Apri un nuovo terminale e usa: wiki status | wiki ingest | wiki ask \"domanda\" | wiki lint"
