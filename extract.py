"""Text extraction: PDF text layer, OCR (macOS Vision via ocrmac) for scans and images."""
import subprocess
import time
import sys
import tempfile
from pathlib import Path

MIN_PAGE_CHARS = 40          # below this a PDF page is treated as a scan
OCR_LANGS = ["fr-FR", "it-IT", "en-US"]


class ExtractError(Exception):
    pass


def ocr_available():
    if sys.platform != "darwin":
        return False
    try:
        import ocrmac  # noqa: F401
        return True
    except ImportError:
        return False


def _ocr_once(image, level):
    from ocrmac import ocrmac
    return ocrmac.OCR(image, recognition_level=level, language_preference=OCR_LANGS).recognize()


def _ocr_image(image):
    # Vision can occasionally return nothing (e.g. under memory pressure): retry, then fast mode
    res = []
    for attempt, level in enumerate(("accurate", "accurate", "fast")):
        if attempt:
            time.sleep(2)
        res = _ocr_once(image, level)
        if sum(len(r[0]) for r in res) >= 20:
            break
    # res: [(text, confidence, (x, y, w, h))], origin bottom-left -> sort top-to-bottom, left-to-right
    rows = sorted(res, key=lambda r: (-round(r[2][1] + r[2][3], 2), r[2][0]))
    return "\n".join(r[0] for r in rows)


def _ocr_pdf_page(pdf_path, index, progress):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        progress(f"OCR pagina {index + 1}/{len(pdf)}")
        img = pdf[index].render(scale=2.5).to_pil()
        return _ocr_image(img)
    finally:
        pdf.close()


def _pdf(path, progress):
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
    except Exception as e:
        raise ExtractError(f"PDF non leggibile ({e.__class__.__name__})")
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise ExtractError("PDF protetto da password: toglila e riprova")
    pages, ocr_pages = [], 0
    for i, page in enumerate(reader.pages):
        txt = (page.extract_text() or "").strip()
        if len(txt) < MIN_PAGE_CHARS:
            if ocr_available():
                txt = _ocr_pdf_page(path, i, progress)
                ocr_pages += 1
            elif not txt:
                progress(f"Pagina {i + 1}: nessun testo e OCR non disponibile")
        pages.append(f"[Pagina {i + 1}]\n{txt}")
    method = "pdf" if ocr_pages == 0 else f"pdf+ocr({ocr_pages} pag.)"
    return "\n\n".join(pages), method


def _image(path, progress):
    if not ocr_available():
        raise ExtractError("OCR non disponibile (serve macOS con il pacchetto ocrmac)")
    progress("OCR immagine")
    if path.suffix.lower() == ".heic":
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "page.png"
            subprocess.run(["sips", "-s", "format", "png", str(path), "--out", str(png)],
                           check=True, capture_output=True)
            return _ocr_image(str(png)), "ocr"
    return _ocr_image(str(path)), "ocr"


def extract_text(path, progress=lambda m: None):
    """Return (text, method)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        text, method = _pdf(path, progress)
    elif ext in (".txt", ".md"):
        text, method = path.read_text(errors="replace"), "testo"
    elif ext == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        text, method = "\n".join(parts), "docx"
    elif ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic"):
        text, method = _image(path, progress)
    else:
        raise ExtractError(f"Formato non supportato: {ext}")
    body = "".join(l for l in text.splitlines() if not l.startswith("[Pagina "))
    if len("".join(body.split())) < 20:
        raise ExtractError("Nessun testo leggibile nel documento")
    return text, method
