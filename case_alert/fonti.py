"""Lettura degli annunci dai siti delle agenzie.

Ogni funzione `leggi_<sito>(sessione, cfg)` restituisce una lista di Annuncio
con i dati presenti nell'elenco dei risultati. Piano e ascensore, quando non
sono nell'elenco, vengono letti dopo dalla pagina di dettaglio, e solo per gli
annunci nuovi che hanno già superato gli altri filtri.
"""
from __future__ import annotations

import json
import math
import re
from urllib.parse import urljoin

from .common import (Annuncio, interpreta_piano, normalizza, numero, scarica, soup)

MAX_PAGINE = 25  # limite di sicurezza per ogni elenco paginato

# Parole con cui le agenzie segnano, nella foto o in un'etichetta, le case
# non più disponibili.
NON_DISPONIBILE = re.compile(
    r"vendut|trattativ|compromess|propost[ae]\s*(accettat|in corso)|sotto\s*offerta|opzionat|aggiudicat",
    re.I,
)


VENDUTA = re.compile(r"vendut|aggiudicat", re.I)


def stato_vendita(*testi) -> str:
    """'venduta', 'trattativa' o '' (disponibile), dalle scritte dell'agenzia."""
    t = " ".join(x for x in testi if x)
    if not NON_DISPONIBILE.search(t):
        return ""
    return "venduta" if VENDUTA.search(t) else "trattativa"


def ripara_codifica(t: str) -> str:
    """Corregge testo con codifica doppia (es. 'NovitÃ' -> 'Novità')."""
    if "Ã" in t or "â" in t:
        try:
            return t.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return t


# --------------------------------------------------------------------------
# Tecnocasa: i dati sono già strutturati in un attributo JSON della pagina.
# --------------------------------------------------------------------------
TECNOCASA_QUARTIERI = [
    "poggiofranco-santa-caterina",
    "picone-carrassi-san-pasquale",          # include anche Mungivacca
    "japigia-san-giorgio-torre-a-mare",
]


def leggi_tecnocasa(sessione, cfg):
    risultati = []
    for q in TECNOCASA_QUARTIERI:
        base = f"https://www.tecnocasa.it/annunci/appartamenti/puglia/bari/bari/{q}.html"
        pagina, totali = 1, 1
        while pagina <= min(totali, MAX_PAGINE):
            url = base if pagina == 1 else f"{base}/pag-{pagina}"
            s = soup(scarica(sessione, url).text)
            el = s.find("estates-index")
            if not el:
                break
            totali = json.loads(el.get(":pagination", "{}")).get("total_pages", 1)
            for e in json.loads(el[":estates"]):
                sub = e.get("subtitle") or ""
                zona = sub.split(" - ", 1)[1] if " - " in sub else ""
                risultati.append(Annuncio(
                    fonte="tecnocasa", id=str(e["id"]), url=e["detail_url"],
                    titolo=e.get("title", ""), zona=zona, indirizzo=sub.split(" - ")[0],
                    prezzo=numero(e.get("price")), mq=numero(e.get("surface")),
                    locali=numero(e.get("rooms")), testo=sub,
                    foto=((e.get("images") or [{}])[0].get("url") or {}).get("gallery_media", ""),
                ))
            pagina += 1
    return risultati


# --------------------------------------------------------------------------
# Professionecasa: elenco HTML filtrabile per quartiere nell'indirizzo.
# --------------------------------------------------------------------------
PROFESSIONECASA_URL = (
    "https://www.professionecasa.it/vendita/casa/bari-quartiere-"
    "poggiofranco_picone_san-pasquale_carrassi-mungivacca_japigia-torre-al-mare"
)


def leggi_professionecasa(sessione, cfg):
    risultati = []
    for pagina in range(1, MAX_PAGINE + 1):
        params = {"uso": "abitativo", "mqmin": cfg["mq_min"]}
        if pagina > 1:
            params["pagina"] = pagina
        s = soup(scarica(sessione, PROFESSIONECASA_URL, params=params).text)
        schede = s.select(".immobile-item")
        if not schede:
            break
        for it in schede:
            a = it.select_one('a[href*="/vendita/"]')
            if not a:
                continue
            href = a["href"]
            # La prima foto porta la scritta "TRATTATIVA IN CORSO", "VENDUTO"...
            # anche nel nome del file (attributo alt).
            foto = it.find("img")
            stato = stato_vendita(foto.get("alt"), foto.get("data-src"), foto.get("src")) if foto else ""
            if stato == "venduta":
                continue
            car = {li.get("class", [""])[0]: li.get_text(" ", strip=True) for li in it.select(".caratteristiche-immobile li")}
            p = it.select_one("p")
            risultati.append(Annuncio(
                fonte="professionecasa", id=href.rstrip("/").split("/")[-1],
                url="https://www.professionecasa.it" + href,
                titolo=(it.select_one("h4") or a).get_text(" ", strip=True),
                indirizzo=(it.select_one("h5").get_text(" ", strip=True) if it.select_one("h5") else ""),
                prezzo=numero(it.select_one("h6").get_text() if it.select_one("h6") else None),
                mq=numero(car.get("superficie")), locali=numero(car.get("locali")),
                testo=p.get_text(" ", strip=True) if p else "",
                foto=(foto.get("data-src") or foto.get("src") or "") if foto else "",
                trattativa=stato == "trattativa",
            ))
        if len(schede) < 12:  # ultima pagina (12 annunci per pagina)
            break
    # elimina eventuali ripetizioni tra pagine
    return list({a.id: a for a in risultati}.values())


# --------------------------------------------------------------------------
# REMAX: pagine per quartiere, il piano è già nella scheda.
# --------------------------------------------------------------------------
REMAX_QUARTIERI = [
    "poggiofranco-santa-caterina",
    "picone-carrassi-san-pasquale-mungivacca",
    "japigia-san-giorgio-torre-a-mare",
]


def leggi_remax(sessione, cfg):
    risultati, visti = [], set()
    for q in REMAX_QUARTIERI:
        for pagina in range(1, MAX_PAGINE + 1):
            params = {"priceMax": cfg["prezzo_max"]}
            if pagina > 1:
                params["page"] = pagina
            s = soup(scarica(sessione, f"https://www.remax.it/vendita-appartamenti/bari/{q}", params=params).text)
            nuove = 0
            for a in s.select('a[href*=".remax.it/vendita-"]'):
                href = a["href"]
                if href in visti or href.startswith("https://www.") or not re.search(r"-\d+-\d+/?$", href):
                    continue
                visti.add(href)
                nuove += 1
                parti = [p.strip() for p in a.get_text("|", strip=True).split("|")]
                titolo = next((p for p in parti if "in vendita a" in p), "")
                prezzo = next((numero(p) for p in parti if "€" in p), None)
                mq = next((numero(p) for p in parti if p.endswith("mq")), None)
                locali = next((numero(p) for p in parti if p.endswith("locali")), None)
                piano = next((p for p in parti if "piano" in p.lower() and not p.endswith("p.")), "")
                idx = parti.index(titolo) if titolo in parti else -1
                indirizzo = parti[idx + 1] if 0 <= idx < len(parti) - 1 and "loc" not in parti[idx + 1] else ""
                an = Annuncio(
                    fonte="remax", id=href.rstrip("/").split("-")[-2] + "-" + href.rstrip("/").split("-")[-1],
                    url=href, titolo=titolo, zona=titolo.split(",")[-1].strip() if "," in titolo else "",
                    indirizzo=indirizzo, prezzo=prezzo, mq=mq, locali=locali, testo=titolo,
                    foto=(a.find("img").get("src") or "").replace("/fit-in/2048x0/", "/fit-in/1024x0/") if a.find("img") else "",
                )
                interpreta_piano(an, piano)
                risultati.append(an)
            if nuove == 0:
                break
    return risultati


# --------------------------------------------------------------------------
# Gabetti: l'elenco non riporta il quartiere ma le coordinate, quindi la zona
# viene stimata dalla posizione sulla mappa.
# --------------------------------------------------------------------------
# Centri approssimativi dei quartieri e raggio in km.
CENTRI_QUARTIERI = {
    "poggiofranco": (41.0995, 16.8690, 1.0),
    "picone": (41.1105, 16.8615, 0.8),
    "san pasquale": (41.1110, 16.8840, 0.8),
    "mungivacca": (41.0955, 16.8875, 0.7),
    "japigia": (41.1075, 16.9030, 1.0),
}


def _distanza_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def quartiere_da_coordinate(lat, lon):
    if lat is None or lon is None:
        return ""
    migliore, dist = "", 99.0
    for nome, (la, lo, raggio) in CENTRI_QUARTIERI.items():
        d = _distanza_km(lat, lon, la, lo)
        if d <= raggio and d < dist:
            migliore, dist = nome, d
    return migliore


TIPI_RESIDENZIALI_GABETTI = {"appartamento", "attico", "mansarda", "loft", "casa-semindipendente"}


def _gabetti_dati(html):
    """Estrae l'elenco 'initialData' (JSON) dal payload Next.js della pagina."""
    testo = html.replace('\\"', '"').replace("\\\\", "\\")
    i = testo.find('"initialData":')
    if i < 0:
        return []
    dati, _ = json.JSONDecoder().raw_decode(testo[i + len('"initialData":'):])
    return dati


def leggi_gabetti(sessione, cfg):
    risultati, visti = [], set()
    for pagina in range(1, MAX_PAGINE + 1):
        url = "https://www.gabetti.it/vendita/bari" + (f"?page={pagina}" if pagina > 1 else "")
        dati = _gabetti_dati(scarica(sessione, url).text)
        nuove = 0
        for d in dati:
            pid = str(d.get("id"))
            if pid in visti:
                continue
            visti.add(pid)
            nuove += 1
            f = d.get("features") or {}
            tipo = d.get("typeSlug") or "immobile"
            if tipo not in TIPI_RESIDENZIALI_GABETTI:
                continue  # negozi, uffici, box, attività...
            desc = d.get("description") or ""
            an = Annuncio(
                fonte="gabetti", id=pid, url=f"https://www.gabetti.it/vendita/bari/{tipo}/{pid}",
                titolo=f"{d.get('type', '')} in {d.get('address', '').strip()}, Bari",
                indirizzo=(d.get("address") or "").strip(), prezzo=numero(d.get("price")),
                mq=numero(d.get("squareMeters") or f.get("surface")), locali=numero(d.get("rooms") or f.get("rooms")),
                lat=d.get("lat"), lon=d.get("lon"), testo=f"{d.get('type', '')} {desc[:600]}",
                foto=(d.get("images") or [""])[0],
            )
            interpreta_piano(an, str(f.get("floor") or ""))
            if f.get("elevator") is not None:
                an.ascensore = bool(f["elevator"])
            # Il quartiere spesso è citato nella descrizione; altrimenti lo
            # stimiamo dalle coordinate.
            m = re.search(r"quartiere\s+([A-Z][\w']+(?:\s+[A-Z][\w']+)?)", desc)
            if m:
                an.zona = m.group(1)
            else:
                an.zona = quartiere_da_coordinate(an.lat, an.lon)
                an.zona_stimata = True
            an.dettaglio_letto = True  # piano e ascensore sono già nei dati
            risultati.append(an)
        if nuove == 0:
            break
    return risultati


# --------------------------------------------------------------------------
# Vistocasa: sito ASP.NET, la paginazione richiede di reinviare il modulo.
# --------------------------------------------------------------------------
def leggi_vistocasa(sessione, cfg):
    url = "https://www.vistocasa.com/it/ricerca.aspx"
    risultati, visti = [], set()
    s = soup(scarica(sessione, url).text)
    # La mappa della prima pagina elenca tutti gli immobili con la prima foto:
    # quelli venduti o in trattativa hanno la scritta nella foto e nel nome del
    # file (es. "VENDUTO X SITO WEB.jpg", "IN TRATTATIVA ....jpg").
    stati = {m.get("id"): stato_vendita(m.get("img_small")) for m in s.find_all("marker")}
    for pagina in range(1, MAX_PAGINE + 1):
        for a in s.select('a[href^="immobile.aspx?ArticoliId="]'):
            pid = a["href"].split("=")[1]
            if pid in visti:
                continue
            visti.add(pid)
            if stati.get(pid) == "venduta":
                continue
            box = a
            while box.parent and len({x["href"] for x in box.parent.select('a[href^="immobile.aspx"]')}) == 1:
                box = box.parent
            parti = [ripara_codifica(p.strip()) for p in box.get_text("|", strip=True).split("|")]
            titolo = next((p for p in parti if " in Vendita" in p or " in Affitto" in p), "")
            if "in Affitto" in titolo:
                continue
            # etichetta "In Trattativa" sulla scheda, o foto "VENDUTO..."
            etichette = [e.get_text(" ", strip=True) for e in box.select(".linguetta")]
            foto = box.find("img")
            stato = stato_vendita(*etichette, foto.get("src") if foto else "") or stati.get(pid, "")
            if stato == "venduta":
                continue

            def valore_prima(etichetta):
                for i, p in enumerate(parti):
                    if p.lower() == etichetta and i > 0:
                        return parti[i - 1]
                return None

            # Struttura: "3 | locali | 78 | m | 2 | superficie | 2 | piano"
            locali = numero(valore_prima("locali"))
            mq = None
            for i, p in enumerate(parti):
                if p == "m" and i > 0:
                    mq = numero(parti[i - 1])
                    break
            an = Annuncio(
                fonte="vistocasa", id=pid, url="https://www.vistocasa.com/it/immobile.aspx?ArticoliId=" + pid,
                titolo=titolo, zona=titolo.split(" - ")[0] if " - " in titolo else "",
                prezzo=next((numero(p) for p in parti if "€" in p or re.fullmatch(r"\d{1,3}(\.\d{3})+\s*\S*", p)), None),
                mq=mq, locali=locali, testo=" ".join(parti[:12]),
                foto=urljoin(url, foto.get("src", "")).replace("/immobili_small/", "/immobili/") if foto else "",
                trattativa=stato == "trattativa",
            )
            interpreta_piano(an, valore_prima("piano") or "")
            risultati.append(an)
        succ = s.find("a", string=str(pagina + 1))
        if not succ:
            break
        m = re.search(r"__doPostBack\('([^']+)'", succ.get("href", ""))
        if not m:
            break
        form = {i["name"]: i.get("value", "") for i in s.select("form input[name]")
                if i.get("type") not in ("submit", "button", "image", "checkbox")}
        form["__EVENTTARGET"], form["__EVENTARGUMENT"] = m.group(1), ""
        import time
        from .common import PAUSA_SECONDI
        time.sleep(PAUSA_SECONDI)
        r = sessione.post(url, data=form, timeout=30)
        r.raise_for_status()
        s = soup(r.text)
    return risultati


# --------------------------------------------------------------------------
# Icona Casa: il sito ha una ricerca che restituisce direttamente JSON.
# --------------------------------------------------------------------------
def leggi_iconacasa(sessione, cfg):
    base = "https://www.iconacasa.com/index.php"
    scarica(sessione, base + "/opportunita")
    token = scarica(sessione, base, params={"option": "com_iproperty", "task": "ajax.getToken", "format": "raw"}).text.strip()
    params = {
        "option": "com_iproperty", "task": "ajax.ajaxSearchCustom", "format": "raw",
        "filter_loc": "Bari", "filter_stype": "1", "filter_price_high": str(cfg["prezzo_max"]),
        token: "1",
    }
    dati = scarica(sessione, base, params=params).json().get("data") or []
    risultati = []
    for d in dati:
        # "name" è lo stato mostrato sulla foto: "In vendita", "Venduto"...
        if normalizza(d.get("name") or "") != "in vendita":
            continue
        alias = d.get("alias") or ""
        risultati.append(Annuncio(
            fonte="iconacasa", id=str(d["id"]),
            url=f"https://www.iconacasa.com/index.php/opportunita/property/{d['id']}-{alias}",
            titolo=f"{(d.get('cat_title') or '').title()} - {d.get('title', '')}",
            zona=d.get("city") or "", indirizzo=d.get("street") or "",
            prezzo=numero(d.get("fprice")), mq=numero(d.get("sqft")), locali=numero(d.get("beds")),
            lat=float(d["latitude"]) if d.get("latitude") else None,
            lon=float(d["longitude"]) if d.get("longitude") else None,
            testo=f"{d.get('cat_title', '')} {d.get('title', '')} {d.get('short_description', '')}",
            foto=("https://www.iconacasa.com" + d["img"].replace("_thumb", "")) if d.get("img") else "",
        ))
    return risultati


FONTI = {
    "tecnocasa": leggi_tecnocasa,
    "professionecasa": leggi_professionecasa,
    "remax": leggi_remax,
    "gabetti": leggi_gabetti,
    "vistocasa": leggi_vistocasa,
    "iconacasa": leggi_iconacasa,
}
