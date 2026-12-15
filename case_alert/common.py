"""Strutture dati e funzioni di supporto condivise da tutte le fonti."""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Optional

import requests
from bs4 import BeautifulSoup, NavigableString, TemplateString

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
# Pausa tra una richiesta e l'altra allo stesso sito, per non sovraccaricarlo.
PAUSA_SECONDI = 1.5


@dataclass
class Annuncio:
    fonte: str
    id: str
    url: str
    titolo: str = ""
    zona: str = ""            # quartiere / microzona, come riportato dal sito
    indirizzo: str = ""
    prezzo: Optional[int] = None
    mq: Optional[int] = None
    locali: Optional[int] = None
    piano_testo: str = ""     # testo grezzo del piano ("2°", "Terra", "Ottavo"...)
    piano: Optional[int] = None   # 0 = terra/rialzato, -1 = seminterrato
    piani_totali: Optional[int] = None
    ultimo_piano: Optional[bool] = None
    ascensore: Optional[bool] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    testo: str = ""           # descrizione breve, usata per le parole escluse
    zona_stimata: bool = False  # True se la zona è dedotta dalle coordinate
    foto: str = ""            # URL della prima foto (per leggere "VENDUTO" ecc.)
    dettaglio_letto: bool = False
    trattativa: bool = False  # il sito la segna "in trattativa" (le vendute si scartano)
    note: list = field(default_factory=list)

    @property
    def chiave(self) -> str:
        return f"{self.fonte}:{self.id}"

    def to_dict(self):
        return asdict(self)


def nuova_sessione() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": USER_AGENT,
        "Accept-Language": "it-IT,it;q=0.9",
    })
    return s


def scarica(sessione: requests.Session, url: str, tentativi: int = 3, **kw) -> requests.Response:
    """GET con pausa di cortesia e nuovi tentativi se il sito è lento o
    risponde con un errore temporaneo."""
    for n in range(tentativi):
        time.sleep(PAUSA_SECONDI * (1 + 3 * n))
        try:
            r = sessione.get(url, timeout=45, **kw)
            if r.status_code in (429, 500, 502, 503, 504) and n < tentativi - 1:
                continue
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout):
            if n == tentativi - 1:
                raise
    raise RuntimeError(f"impossibile scaricare {url}")


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def normalizza(testo: str) -> str:
    """Minuscolo, senza accenti e spazi doppi: per confronti robusti."""
    t = unicodedata.normalize("NFKD", testo or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip().lower()


def numero(testo) -> Optional[int]:
    """Estrae un intero da testi come '€ 230.000', '73 mq', '3 locali'."""
    if testo is None:
        return None
    if isinstance(testo, (int, float)):
        return int(testo)
    m = re.search(r"\d[\d.]*", str(testo))
    if not m:
        return None
    try:
        return int(m.group(0).replace(".", ""))
    except ValueError:
        return None


ORDINALI = {
    "primo": 1, "secondo": 2, "terzo": 3, "quarto": 4, "quinto": 5,
    "sesto": 6, "settimo": 7, "ottavo": 8, "nono": 9, "decimo": 10,
    "undicesimo": 11, "dodicesimo": 12,
}


def interpreta_piano(a: Annuncio, testo: str) -> None:
    """Riempie piano / piani_totali / ultimo_piano partendo dal testo del sito."""
    if not testo:
        return
    a.piano_testo = testo.strip()
    t = normalizza(testo)
    if "ultimo" in t or "attico" in t:
        a.ultimo_piano = True
    if "seminterrato" in t or "interrato" in t:
        a.piano = -1
    elif "terra" in t or "rialzato" in t:
        a.piano = 0
    else:
        m = re.search(r"(-?\d+)", t)
        if m:
            a.piano = int(m.group(1))
        else:
            for parola, n in ORDINALI.items():
                if re.search(rf"\b{parola}\b", t):
                    a.piano = n
                    break
    # Formati tipo "3 di 5" (Tecnocasa)
    m = re.search(r"\bdi\s+(\d+)", t)
    if m:
        a.piani_totali = int(m.group(1))
    if a.piano is not None and a.piani_totali and a.piano >= a.piani_totali:
        a.ultimo_piano = True


def interpreta_ascensore(testo: str) -> Optional[bool]:
    t = normalizza(testo)
    if not t:
        return None
    if t.startswith(("si", "presente", "1", "yes")):
        return True
    if t.startswith(("no", "assente", "0")):
        return False
    return None


def leggi_dettaglio_generico(a: Annuncio, html: str) -> None:
    """Cerca piano, ascensore e piani totali nella pagina di dettaglio.

    Le pagine dei vari siti espongono queste informazioni come coppie
    etichetta/valore; leggendo il testo con un separatore le ritroviamo
    tutte con le stesse espressioni regolari.
    """
    s = soup(html)
    for tag in s(["script", "style", "noscript"]):
        tag.decompose()
    # include anche il testo dentro <template> (usato ad es. da Tecnocasa)
    testo = s.get_text("|", strip=True, types=(NavigableString, TemplateString))
    testo = re.sub(r"\s*\|\s*", " | ", testo)

    if a.piano is None:
        for m in re.finditer(r"\bPiano\s*:?\s*\|\s*([^|]{1,30})", testo):
            valore = m.group(1)
            if re.search(r"filtri|cottura|piani", valore, re.I):
                continue  # etichette di menu o testo non pertinente
            interpreta_piano(a, valore)
            if a.piano is not None:
                break
    if a.piani_totali is None:
        m = re.search(r"(?:Totale piani|Piani(?: totali| edificio| dello stabile)?)\s*:?\s*\|\s*(\d+)\s*\|", testo, re.I)
        if m:
            a.piani_totali = int(m.group(1))
            if a.piano is not None and a.piano >= a.piani_totali:
                a.ultimo_piano = True
    if a.ascensore is None:
        m = re.search(r"\bAscensore\s*:?\s*\|\s*([^|]{1,15})", testo)
        if m:
            a.ascensore = interpreta_ascensore(m.group(1))

    # Ricerca nel testo libero della descrizione, come ultima risorsa.
    low = normalizza(testo.replace("|", " "))
    if a.ascensore is None:
        if re.search(r"(senza|privo di|priva di|sprovvist\w+ di|non (e )?(dotat|fornit|servit)\w+ (di|da)|assenza di|non c'e) (l')?ascensore", low):
            a.ascensore = False
        elif re.search(r"\b(con|dotat\w+ di|servit\w+ da|munit\w+ di|fornit\w+ di|provvist\w+ di|presenza (di|dell)) (l')?ascensore", low) \
                or re.search(r"\bascensore (condominiale|presente)\b", low):
            a.ascensore = True
    if a.ultimo_piano is None and re.search(r"\bultimo piano\b", low):
        a.ultimo_piano = True
    if a.piano is None:
        m = re.search(r"\b(?:al|sito al|posto al|situato al) (piano terra|piano rialzato|primo|secondo|terzo|quarto|quinto|sesto|settimo|ottavo|nono|decimo|\d+)\s*(?:°|o)?\s*piano?", low)
        if m:
            interpreta_piano(a, m.group(1))
    a.dettaglio_letto = True
