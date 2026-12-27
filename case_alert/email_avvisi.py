"""Lettura degli avvisi email di Immobiliare.it e Idealista.

Questi due portali bloccano i programmi automatici, quindi non li leggiamo
direttamente: imposti sul sito una ricerca salvata con i tuoi filtri e attivi
l'avviso email; questo modulo legge quelle email dalla tua casella (IMAP) e ne
estrae gli annunci.
"""
from __future__ import annotations

import email
import imaplib
import os
import re
import time
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from urllib.parse import urljoin, urlparse

import requests

from .common import Annuncio, USER_AGENT, numero, soup

SCHEMI = [
    ("immobiliare", re.compile(r"https?://(?:www\.)?immobiliare\.it/annunci/(\d+)")),
    ("idealista", re.compile(r"https?://(?:www\.)?idealista\.(?:it|com)/(?:it/)?immobile/(\d+)")),
]


def _riconosci(url: str):
    for fonte, rx in SCHEMI:
        m = rx.search(url)
        if m:
            return fonte, m.group(1)
    return None


def _risolvi_redirect(url: str, sessione: requests.Session, max_salti: int = 6) -> str:
    """I link nelle email passano spesso da un tracciatore: seguiamo i redirect
    senza mai aprire la pagina finale del portale."""
    for _ in range(max_salti):
        if _riconosci(url):
            return url
        try:
            r = sessione.head(url, allow_redirects=False, timeout=15)
            if r.status_code in (405, 403):
                r = sessione.get(url, allow_redirects=False, timeout=15, stream=True)
                r.close()
        except requests.RequestException:
            return url
        dest = r.headers.get("Location")
        if not dest:
            return url
        url = urljoin(url, dest)
    return url


def _corpo_html(msg) -> str:
    parti = msg.walk() if msg.is_multipart() else [msg]
    for p in parti:
        if p.get_content_type() == "text/html":
            return p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
    for p in (msg.walk() if msg.is_multipart() else [msg]):
        if p.get_content_type() == "text/plain":
            testo = p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
            return "<pre>" + re.sub(r"(https?://\S+)", r'<a href="\1">\1</a>', testo) + "</pre>"
    return ""


def _altro_annuncio(blocco, pid: str) -> bool:
    """True se il blocco contiene il link di un annuncio diverso da pid
    (riconosciuto direttamente, senza seguire i redirect)."""
    for x in blocco.find_all("a", href=True):
        ric = _riconosci(x["href"])
        if ric and ric[1] != pid:
            return True
    return False


def annunci_da_html(corpo: str, sessione: requests.Session, domini_sconosciuti=None) -> list[Annuncio]:
    s = soup(corpo)
    trovati: dict[str, Annuncio] = {}
    for a in s.find_all("a", href=True):
        href = a["href"].strip()
        if not href.startswith("http"):
            continue
        url = href if _riconosci(href) else _risolvi_redirect(href, sessione)
        ric = _riconosci(url)
        if not ric:
            if domini_sconosciuti is not None:
                # per capire, dal log, se i link degli annunci non vengono riconosciuti
                domini_sconosciuti.add(urlparse(url).netloc + "/" + urlparse(url).path.strip("/").split("/")[0])
            continue
        fonte, pid = ric
        chiave = f"{fonte}:{pid}"
        # Il "blocco" dell'annuncio nell'email: risaliamo finché il contenitore
        # contiene un solo annuncio.
        box = a
        while box.parent is not None and box.parent.name not in ("body", "html", "[document]"):
            testo_padre = box.parent.get_text(" ", strip=True)
            if len(testo_padre) > 700 or _altro_annuncio(box.parent, pid):
                break
            box = box.parent
        testo = box.get_text(" | ", strip=True)
        an = trovati.get(chiave) or Annuncio(fonte=fonte, id=pid, url=url.split("?")[0])
        titolo = a.get_text(" ", strip=True).replace("\ufeff", "").strip()
        if len(titolo) > len(an.titolo) and not titolo.lower().startswith(("vedi", "scopri", "http")):
            an.titolo = titolo[:120]
            # "Trilocale via Giovanni Gentile 55I, Japigia, Bari": il quartiere
            # è la penultima parte, se non è un numero civico
            parti = [x.strip() for x in titolo.split(",")]
            if len(parti) >= 3 and parti[-1].lower() == "bari" and not re.search(r"\d", parti[-2]):
                an.zona = parti[-2]
        if not an.foto:
            for img in box.find_all("img", src=True):
                src = img["src"]
                if src.startswith("http") and not re.search(r"logo|icon|pixel|track|badge|spacer", src, re.I):
                    an.foto = src
                    break
        if an.prezzo is None:
            m = re.search(r"€\s*([\d.]{4,})|([\d.]{5,})\s*€", testo)
            if m:
                an.prezzo = numero(m.group(1) or m.group(2))
        if an.mq is None:
            m = re.search(r"(\d{2,4})\s*(?:m²|mq|m2)", testo)
            if m:
                an.mq = int(m.group(1))
        if an.locali is None:
            m = re.search(r"(\d+)\s*local[ei]", testo, re.I)
            if m:
                an.locali = int(m.group(1))
        an.testo = (an.testo + " " + testo)[:800]
        trovati[chiave] = an
    return list(trovati.values())


def _cartella(imap, predefinita: str) -> str:
    """Su Gmail usa "Tutti i messaggi" (trova gli avvisi anche se archiviati o
    spostati da un filtro); il nome cambia con la lingua, quindi la cerchiamo
    per il suo attributo \\All."""
    try:
        _, righe = imap.list()
        for r in righe or []:
            r = r.decode("utf-8", "replace")
            if "\\All" in r:
                nome = r.rsplit(' "/" ', 1)[-1].strip()
                return nome if nome.startswith('"') else f'"{nome}"'
    except Exception:
        pass
    return predefinita


def _accedi(server: str, utente: str, password: str) -> imaplib.IMAP4_SSL:
    """Accesso a Gmail. A volte Gmail risponde "BAD Failed to parse your
    command" al comando LOGIN: si riprova, alternando LOGIN e AUTHENTICATE
    PLAIN. Le password per le app si possono incollare con o senza spazi."""
    utente, password = utente.strip(), re.sub(r"\s+", "", password)
    errore = None
    for tentativo in range(4):
        imap = imaplib.IMAP4_SSL(server)
        try:
            if tentativo % 2 == 0:
                imap.authenticate("PLAIN", lambda _: f"\0{utente}\0{password}".encode())
            else:
                imap.login(utente, password)
            return imap
        except imaplib.IMAP4.error as e:
            errore = e
            try:
                imap.logout()
            except Exception:
                pass
            if "AUTHENTICATIONFAILED" in str(e) or "Invalid credentials" in str(e):
                raise  # utente o password sbagliati: inutile riprovare
            print(f"Accesso email non riuscito (tentativo {tentativo + 1}), riprovo")
            time.sleep(5 * (tentativo + 1))
    raise errore


def leggi_email(cfg: dict) -> list[Annuncio]:
    utente = os.environ.get("EMAIL_UTENTE")
    password = os.environ.get("EMAIL_PASSWORD_APP")
    if not utente or not password:
        print("Email non configurata: salto Immobiliare.it e Idealista.")
        return []
    c = cfg.get("email", {})
    dal = (datetime.now() - timedelta(days=c.get("giorni_da_controllare", 3))).strftime("%d-%b-%Y")
    sessione = requests.Session()
    sessione.headers["User-Agent"] = USER_AGENT
    risultati = []
    with _accedi(c.get("server_imap", "imap.gmail.com"), utente, password) as imap:
        imap.select(_cartella(imap, c.get("cartella", "INBOX")), readonly=True)  # non segna come lette
        for mittente in c.get("mittenti", []):
            _, dati = imap.search(None, "SINCE", dal, "FROM", f'"{mittente}"')
            numeri = dati[0].split()
            letti, sconosciuti = 0, set()
            for num in numeri:
                _, msg_dati = imap.fetch(num, "(RFC822)")
                msg = email.message_from_bytes(msg_dati[0][1])
                oggetto = str(make_header(decode_header(msg.get("Subject", ""))))
                for an in annunci_da_html(_corpo_html(msg), sessione, sconosciuti):
                    an.note.append(f"dall'email: {oggetto[:80]}")
                    risultati.append(an)
                    letti += 1
            # solo numeri e nomi di siti: il log può essere pubblico
            print(f"Email da {mittente} negli ultimi {c.get('giorni_da_controllare', 3)} giorni: "
                  f"{len(numeri)}, annunci trovati: {letti}")
            if numeri and not letti:
                print("  link non riconosciuti:", sorted(sconosciuti)[:15])
    # stesso annuncio in più email: teniamo il primo
    return list({a.chiave: a for a in risultati}.values())
