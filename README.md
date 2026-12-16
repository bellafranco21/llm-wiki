# LLM Wiki — archivio di casa (tutto locale)

Wiki personale secondo il metodo "LLM wiki" di Karpathy: i documenti originali restano in `~/Archivio/fonti/`,
Gemma (LM Studio, sul Mac mini) li legge e mantiene pagine markdown collegate in `~/Archivio/wiki/`,
e risponde alle domande citando il documento originale. **Nessun dato esce dal Mac.**

## Cartelle (`~/Archivio`, permessi solo per il proprietario)

```
fonti/        documenti originali (mai modificati)
  tasse/  assicurazioni/auto/  assicurazioni/casa/  assicurazioni/scolastica/  casa/  auto/  scuola/  regali/  telefonia/  da-smistare/
testo/        testo estratto (PDF + OCR di macOS per le scansioni)
wiki/         indice.md, registro.md, pagine per argomento, fonti/ (una scheda per documento)
```

Si possono creare sotto-cartelle (es. `tasse/2026/`) e nuove cartelle a mano: l'argomento lo decide la prima cartella (una cartella nuova diventa un argomento nuovo).
In `da-smistare/` Gemma propone l'argomento nel registro, senza spostare il file.

## Comandi

- `wiki status` — documenti, pagine, spazio
- `wiki ingest` — legge i documenti nuovi o modificati e aggiorna il wiki
- `wiki ask "Quanto paghiamo di tasse?"` — risposta con le fonti
- `wiki lint` — scadenze (60 giorni), conflitti, link rotti, documenti non letti
- `wiki prova` — prova completa con 3 documenti finti, in una cartella temporanea
- `wiki verifica` — ricontrolla numeri e date di tutte le pagine contro i documenti (senza AI)
- `wiki backup ora | auto | login | stato` — backup dell'archivio (di solito lo gestisce l'Home Hub)

## Privacy

- Solo LM Studio su 127.0.0.1; nessuna API esterna.
- Numeri di contratto, polizza, fiscali e IBAN nel wiki: solo le ultime 4 cifre.
- I dati non sono nel repository git (il codice è qui, i dati in `~/Archivio`).

## Installazione

`./setup.sh` (una volta). Modello e lingua in `config.json`.

## GitHub

Repository privato `bellafranco21/llm-wiki` (solo codice). Si salva dall'Home Hub (**⇪ Salva su GitHub**, `maintenance.git_save`): l'archivio, il testo estratto, le pagine del wiki e qualsiasi PDF/foto fuori da `tests/fixtures/` vengono bloccati anche se `.gitignore` fosse sbagliato.

## Accuratezza: controllo automatico di numeri e date

Dopo ogni lettura il codice (non Gemma) controlla che ogni importo, numero e data scritto nelle pagine si trovi nel testo del documento (`verify.py`: formati italiani, francesi e inglesi normalizzati). Se non lo trova, la riga viene segnata **⚠ da verificare (non trovato nel documento: …)**; `wiki lint`, `wiki status` e l'Hub (📂 Archivio) contano e elencano le pagine da controllare.

## Backup

`backup.py` (stesso sistema di Liste di famiglia): ogni notte una copia di `~/Archivio` in `~/Backups/llm-wiki/` (30 copie, permessi 600); ogni 24 h una copia cifrata AES-256 su OneDrive (cartella dell'app › `llm-wiki`), verificata decifrandola. Password: quella del backup di Liste di famiglia nel Portachiavi (oppure una propria: `security add-generic-password -a llm-wiki -s llm-wiki-backup -w`). Lo avvia l'Home Hub ogni 15 minuti (`wiki backup auto`); OneDrive si collega da Hub → 📂 Archivio → ☁️ Collega OneDrive. Ripristino: istruzioni in testa a `backup.py`.

## Risposte con citazioni

`wiki ask` dà a Gemma le pagine del wiki **e** i passaggi del testo originale più vicini alla domanda, con il numero di pagina (`[Pagina N]` scritto all'ingest). Ogni dato importante è seguito da *(documento, pag. N)* e da una breve citazione «…»; l'elenco "Fonti" indica le pagine citate. Nell'Home Hub ogni documento citato ha il pulsante 📄 per aprirlo.
