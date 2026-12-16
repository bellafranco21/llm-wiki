"""Unit tests — synthetic fixtures only, LLM mocked. Never touches ~/Archivio."""
import datetime as dt
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "tests" / "fixtures"

from common import (Archive, broken_links, chunk_text, mask_numbers, regenerate_index,  # noqa: E402
                    source_slug, topic_for)
from extract import ExtractError, extract_text, ocr_available  # noqa: E402


class FakeLLM:
    """Returns canned answers based on the system prompt."""
    def __init__(self):
        self.calls = []

    def chat(self, system, user, max_tokens=2000):
        self.calls.append((system, user))
        if system.startswith("Sei un archivista preciso. Scrivi la scheda"):
            return ("TITOLO: Contratto 99887766554\nTIPO: contratto\nEMITTENTE: Test SA\n"
                    "DATA_DOCUMENTO: 2026-01-10\nPERIODO: 2026\nDESCRIZIONE: Documento di prova\n\n"
                    "## Fatti chiave\n- Polizza 99887766554, premio 318,40 €\n\n"
                    "## Scadenze\n- 2027-01-10 — rinnovo\n\n## Da verificare\n- Niente da segnalare")
        if system.startswith("Sei il curatore"):
            return "```markdown\n# Pagina\n\nRiassunto.\n\n## Situazione attuale\n- premio 318,40 €\n```"
        if system.startswith("Classifica"):
            return '{"argomento": "assicurazione-casa", "motivo": "prova"}'
        if system.startswith("Hai l'indice"):
            return '{"pagine": ["assicurazione-casa.md", "../../etc/passwd", "inesistente.md"]}'
        if system.startswith("Rispondi alla domanda"):
            return "Il premio è 318,40 €."
        return "- fatto"


class TestHelpers(unittest.TestCase):
    def test_mask(self):
        s = mask_numbers("polizza AUT-55667788-01 fiscale 9912345678901 il 2026-09-15 importo 1 234,56 € parti 3,5")
        self.assertIn("••••8801", s)
        self.assertIn("••••8901", s)
        self.assertIn("2026-09-15", s)
        self.assertIn("1 234,56 €", s)
        self.assertNotIn("55667788", s)

    def test_mask_iban(self):
        s = mask_numbers("IBAN FR76 3000 6000 0112 3456 7890 189")
        self.assertNotIn("3456", s)
        self.assertTrue(s.endswith("0189"))

    def test_chunk(self):
        text = "\n\n".join("x" * 100 for _ in range(50))
        chunks = chunk_text(text, 1000)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))
        self.assertEqual(sum(c.count("x") for c in chunks), 5000)
        self.assertEqual(chunk_text("breve", 1000), ["breve"])
        self.assertTrue(all(len(c) <= 500 for c in chunk_text("y" * 2000, 500)))

    def test_topics_and_slug(self):
        self.assertEqual(topic_for("assicurazioni/auto/a.pdf")[0], "assicurazione-auto")
        self.assertEqual(topic_for("tasse/2026/avis.pdf")[0], "tasse")
        self.assertIsNone(topic_for("da-smistare/x.pdf"))
        self.assertEqual(topic_for("telefonia/fattura.pdf"), ("telefonia", "Telefonia"))
        self.assertEqual(topic_for("Banca Online/x.pdf"), ("banca-online", "Banca online"))
        self.assertEqual(source_slug("assicurazioni/casa/Contrat Habitation é.pdf"),
                         "assicurazioni-casa-contrat-habitation-e")


class TestExtract(unittest.TestCase):
    def test_pdf_text(self):
        text, method = extract_text(FIX / "contrat-auto.pdf")
        self.assertEqual(method, "pdf")
        self.assertIn("Tous risques", text)

    def test_txt_and_unsupported(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "nota.txt"
            p.write_text("Nota di prova con abbastanza testo da leggere.")
            self.assertEqual(extract_text(p)[1], "testo")
            empty = Path(d) / "vuoto.txt"
            empty.write_text(" ")
            with self.assertRaises(ExtractError):
                extract_text(empty)
            with self.assertRaises(ExtractError):
                extract_text(Path(d) / "x.xyz")

    @unittest.skipUnless(ocr_available(), "OCR solo su macOS con ocrmac")
    def test_scan_ocr(self):
        text, method = extract_text(FIX / "contrat-habitation-scan.pdf")
        self.assertIn("ocr", method)
        self.assertIn("Habitat", text)


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.archive = Archive(self.tmp)
        self.archive.init()
        self.cfg = {"wiki_language": "italiano", "chunk_chars": 6000}
        shutil.copy(FIX / "contrat-auto.pdf", self.archive.fonti / "assicurazioni/auto/contrat-auto.pdf")
        shutil.copy(FIX / "avis-impot-2026.pdf", self.archive.fonti / "da-smistare/avis.pdf")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_init_permissions(self):
        self.assertEqual(os.stat(self.tmp).st_mode & 0o777, 0o700)
        for sub in ("tasse", "assicurazioni/auto", "assicurazioni/casa", "da-smistare"):
            self.assertTrue((self.archive.fonti / sub).is_dir())

    def test_ingest_skip_and_index(self):
        from ingest import run_ingest
        llm = FakeLLM()
        ok, err = run_ingest(self.archive, llm, self.cfg, progress=lambda m: None)
        self.assertEqual((ok, err), (2, 0))
        page = (self.archive.wiki_fonti / "assicurazioni-auto-contrat-auto.md").read_text()
        self.assertNotIn("99887766554", page)            # masked
        self.assertIn("••••6554", page)
        self.assertIn("fonte: fonti/assicurazioni/auto/contrat-auto.pdf", page)
        topic = (self.archive.wiki / "assicurazione-auto.md").read_text()
        self.assertNotIn("```", topic)
        self.assertIn("fonti/assicurazioni-auto-contrat-auto.md", topic)   # link guaranteed
        self.assertFalse((self.archive.wiki / "tasse.md").exists())        # inbox: no topic update
        self.assertTrue((self.archive.fonti / "da-smistare/avis.pdf").exists())  # not moved
        self.assertIn("proposta argomento", self.archive.registro.read_text())
        self.assertIn("## Documenti", self.archive.indice.read_text())
        self.assertTrue((self.archive.testo / "assicurazioni/auto/contrat-auto.pdf.txt").exists())
        self.assertEqual(broken_links(self.archive), [])
        # the fake summary has values that are not in the document: marked for checking, never silently kept
        self.assertIn("⚠ da verificare", page)
        n = len(llm.calls)
        self.assertEqual(run_ingest(self.archive, llm, self.cfg, progress=lambda m: None), (0, 0))
        self.assertEqual(len(llm.calls), n)               # unchanged files skipped

    def test_lint(self):
        from ingest import run_ingest
        from lint import run_lint
        run_ingest(self.archive, FakeLLM(), self.cfg, progress=lambda m: None)
        (self.archive.wiki / "orfana.md").write_text("# Orfana\n\n[rotto](fonti/non-esiste.md)\n")
        r = run_lint(self.archive, progress=lambda m: None, today=dt.date(2026, 12, 13))
        self.assertEqual(len(r["soon"]), 2)
        self.assertEqual(len(r["broken"]), 1)
        self.assertEqual(r["pending"], [])

    def test_ask_path_safety(self):
        from ask import ask
        from ingest import run_ingest
        shutil.copy(FIX / "contrat-auto.pdf", self.archive.fonti / "assicurazioni/casa/c.pdf")
        run_ingest(self.archive, FakeLLM(), self.cfg, progress=lambda m: None)
        answer, sources = ask(self.archive, FakeLLM(), self.cfg, "Quanto paghiamo?", progress=lambda m: None)
        self.assertIn("318,40", answer)
        self.assertIn("fonti/assicurazioni/casa/c.pdf", sources)

    def test_recheck_existing_pages(self):
        from ingest import run_ingest
        from verify import MARK, recheck_archive
        run_ingest(self.archive, FakeLLM(), self.cfg, progress=lambda m: None)
        page = self.archive.wiki_fonti / "assicurazioni-auto-contrat-auto.md"
        page.write_text(page.read_text().replace(MARK, "").replace("(non trovato nel documento: ", "(x: "))
        self.assertGreater(recheck_archive(self.archive, progress=lambda m: None), 0)
        self.assertIn(MARK, page.read_text())

    def test_excerpts_and_citations(self):
        from ask import cite, excerpts
        (self.archive.testo / "tasse").mkdir(parents=True, exist_ok=True)
        (self.archive.testo / "tasse/avis.pdf.txt").write_text(
            "[Pagina 1]\nAvis d'impôt 2026\nIntroduction générale du document fiscal.\n\n"
            "[Pagina 2]\nImpôt sur le revenu net : 6 480 EUR\nReste à payer : 380 EUR avant le 15/09/2026.\n")
        text, used = excerpts(self.archive, ["fonti/tasse/avis.pdf"], "Quanto resta da pagare di impôt?", "380")
        self.assertIn("[D1 p.2]", text)
        self.assertEqual(used["D1 p.2"], ("fonti/tasse/avis.pdf", 2))
        answer, cited = cite("Restano 380 € [D1 p.2] «Reste à payer : 380 EUR» [wiki] e altro [D9 p.9].", used)
        self.assertEqual(answer, "Restano 380 € (avis.pdf, pag. 2) «Reste à payer : 380 EUR» e altro .")
        self.assertEqual(cited, {"fonti/tasse/avis.pdf": [2]})

    def test_regenerate_index_empty(self):
        self.assertEqual(regenerate_index(self.archive), (0, 0))


class TestPrivacyGuard(unittest.TestCase):
    def test_git_save_refuses_personal_files(self):
        from maintenance import is_private
        for p in ("fonti/tasse/avis.pdf", "wiki/tasse.md", "testo/x.txt", ".stato.json", "scan.pdf", "foto.jpg"):
            self.assertTrue(is_private(p), p)
        for p in ("ingest.py", "README.md", "tests/fixtures/contrat-auto.pdf"):
            self.assertFalse(is_private(p), p)


@unittest.skipUnless(os.environ.get("WIKI_E2E") == "1", "end-to-end con LM Studio: WIKI_E2E=1")
class TestEndToEnd(unittest.TestCase):
    """Real Gemma, synthetic fixtures, temporary archive (never ~/Archivio)."""
    def test_full(self):
        from ask import ask
        from common import load_config
        from ingest import run_ingest
        from llm import LocalLLM
        with tempfile.TemporaryDirectory() as d:
            a = Archive(d)
            a.init()
            shutil.copy(FIX / "avis-impot-2026.pdf", a.fonti / "tasse/avis.pdf")
            shutil.copy(FIX / "contrat-auto.pdf", a.fonti / "assicurazioni/auto/auto.pdf")
            shutil.copy(FIX / "contrat-habitation-scan.pdf", a.fonti / "assicurazioni/casa/casa.pdf")
            cfg = load_config()
            llm = LocalLLM(cfg)
            self.assertEqual(run_ingest(a, llm, cfg)[1], 0)
            answer, sources = ask(a, llm, cfg, "Qual è la franchigia dell'assicurazione auto?")
            print("\nRisposta:", answer, "\nFonti:", sources)
            self.assertIn("300", answer)


if __name__ == "__main__":
    unittest.main()
