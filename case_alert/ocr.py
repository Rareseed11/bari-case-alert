"""Lettura della scritta sulla prima foto ("VENDUTO", "IN TRATTATIVA"...).

Molte agenzie segnano le case non più disponibili solo con una scritta
sovrapposta alla foto. Qui la leggiamo con un OCR (RapidOCR, gratuito e
senza servizi esterni), solo per gli annunci che hanno già superato tutti
gli altri filtri.
"""
from __future__ import annotations

import io
import re
import threading

_ocr = None
_lock = threading.Lock()

# L'OCR sbaglia spesso qualche lettera nelle scritte grafiche
# ("ENDUTO", "INTRATTAIVA"): cerchiamo pezzi di parola robusti.
SCRITTE = re.compile(r"ENDUT|VENDU|TRATTA|TRATIA|COMPROMES|SOTTOOFFERT|PROPOSTAACC|OPZIONAT|AGGIUDICAT")


def _motore():
    global _ocr
    with _lock:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = RapidOCR()
    return _ocr


def testo_foto(contenuto: bytes) -> str:
    from PIL import Image
    im = Image.open(io.BytesIO(contenuto)).convert("RGB")
    # Le miniature sono troppo piccole per leggere la scritta: ingrandiamo.
    if im.width < 900:
        f = 900 / im.width
        im = im.resize((900, int(im.height * f)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92)
    risultato, _ = _motore()(buf.getvalue())
    return " ".join(r[1] for r in (risultato or []))


def scritta_non_disponibile(testo: str) -> str:
    """Restituisce il pezzo di scritta trovato, oppure stringa vuota."""
    compatto = re.sub(r"[^A-Z]", "", testo.upper().replace("0", "O"))
    m = SCRITTE.search(compatto)
    return m.group(0) if m else ""


def foto_non_disponibile(url: str, sessione) -> str:
    """Scarica la foto e dice se riporta una scritta tipo VENDUTO/TRATTATIVA."""
    if not url:
        return ""
    r = sessione.get(url, timeout=45)
    r.raise_for_status()
    return scritta_non_disponibile(testo_foto(r.content))
