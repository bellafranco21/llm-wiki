"""verify.py: numbers and dates written by Gemma must be in the document (synthetic text only)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from verify import MARK, check_page, count_flags, dates_in, numbers_in  # noqa: E402

DOC = """Avis d'impôt 2026 sur les revenus de l'année 2025
Revenu fiscal de référence : 84 210 €
Nombre de parts : 3,5
Impôt net : 6 480 EUR — reste à payer 380,00 €
Date limite de paiement : 15/09/2026
Prime annuelle 742,80 € ; franchise 1.250,00 € ; échéance le 1er mars 2027
Numéro fiscal : 9912345678901"""


class Verify(unittest.TestCase):
    def test_normalisation(self):
        n = numbers_in(DOC)
        for v in ("84210", "3.5", "6480", "380", "742.8", "1250"):
            self.assertIn(v, n)
        self.assertEqual(dates_in(DOC), {"2026-09-15", "2027-03-01"})
        self.assertEqual(dates_in("scade il 15 settembre 2026 / due 2026-10-01"), {"2026-09-15", "2026-10-01"})

    def test_page_ok_and_flagged(self):
        page = """---
titolo: Avviso 2026
data_documento: 2026-09-15
---
# Avviso d'imposta 2026

## Fatti chiave
- Reddito di riferimento: 84 210 € ([fonte](fonti/tasse-avis.md))
- Imposta netta: 6.480,00 €
- Parti fiscali: 3,5
- Numero fiscale: ••••8901
- Resto da pagare: 390 €

## Scadenze
- 2026-09-15 — pagamento del saldo
- 2026-09-30 — seconda rata

## Da verificare
- Niente da segnalare
"""
        out, n = check_page(page, DOC)
        self.assertEqual(n, 2)
        flagged = [l for l in out.splitlines() if MARK in l]
        self.assertTrue(flagged[0].startswith("- Resto da pagare: 390 €"))
        self.assertIn("390", flagged[0])
        self.assertTrue(flagged[1].startswith("- 2026-09-30"))
        self.assertIn("data_documento: 2026-09-15", out)                 # front matter untouched
        self.assertEqual(count_flags(out), 2)
        again, n2 = check_page(out, DOC)                                    # idempotent
        self.assertEqual((again, n2), (out, 0))

    def test_several_sources(self):
        page = "- Premio auto 742,80 €\n- Premio casa 318,40 €\n"
        self.assertEqual(check_page(page, DOC)[1], 1)
        self.assertEqual(check_page(page, DOC, "Prime annuelle : 318,40 €")[1], 0)


if __name__ == "__main__":
    unittest.main()
