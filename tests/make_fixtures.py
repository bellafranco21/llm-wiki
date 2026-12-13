"""Generate the synthetic test documents (all names, numbers and amounts are invented)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent / "fixtures"

TAX = [
    "DIRECTION GENERALE DES FINANCES PUBLIQUES",
    "Avis d'impot 2026 sur les revenus de l'annee 2025",
    "Declarant 1 : Martin DUPONTEL    Declarant 2 : Claire DUPONTEL",
    "Numero fiscal : 9912345678901",
    "Revenu fiscal de reference : 84 210 EUR",
    "Nombre de parts : 3,5",
    "Impot sur le revenu net : 6 480 EUR",
    "Prelevement a la source deja verse : 6 100 EUR",
    "Reste a payer : 380 EUR",
    "Date limite de paiement : 2026-09-15",
]

CAR = [
    "ASSURANCE AUTO - CONDITIONS PARTICULIERES",
    "Assureur : Mutuelle Fictive des Conducteurs",
    "Contrat n. AUT-55667788-01",
    "Assure : Martin DUPONTEL",
    "Vehicule : Citroen C4 Grand Picasso, immatriculation XX-123-YY",
    "Formule : Tous risques",
    "Franchise dommages : 300 EUR ; franchise bris de glace : 0 EUR",
    "Assistance 0 km incluse",
    "Prime annuelle : 742,80 EUR",
    "Echeance principale : 2027-03-01",
]

HOME = [
    "ASSURANCE HABITATION - CONDITIONS PARTICULIERES",
    "Assureur : Habitat Imaginaire SA",
    "Contrat n. MRH-11223344",
    "Logement : appartement 4 pieces, 92 m2, Paris",
    "Garanties : incendie, degats des eaux, vol, responsabilite civile",
    "Capital mobilier assure : 40 000 EUR",
    "Franchise generale : 150 EUR",
    "Prime annuelle : 318,40 EUR",
    "Echeance : 2027-01-10",
]


def _esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf(lines, path):
    """Minimal valid one-page PDF with a real text layer (no external deps)."""
    content = "BT /F1 11 Tf 50 780 Td 16 TL\n" + "".join(f"({_esc(l)}) Tj T*\n" for l in lines) + "ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)


def scan_pdf(lines, path):
    """Image-only PDF (no text layer), to exercise OCR."""
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 30)
    except OSError:
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 30)
        except OSError:
            font = ImageFont.load_default()
    for i, l in enumerate(lines):
        d.text((90, 120 + i * 52), l, fill="black", font=font)
    img.save(path, "PDF", resolution=150)


if __name__ == "__main__":
    HERE.mkdir(exist_ok=True)
    text_pdf(TAX, HERE / "avis-impot-2026.pdf")
    text_pdf(CAR, HERE / "contrat-auto.pdf")
    scan_pdf(HOME, HERE / "contrat-habitation-scan.pdf")
    print("fixtures ok")
