"""Posizione delle case per la mappa della pagina web.

- Gabetti e Icona Casa danno le coordinate: le usiamo così come sono.
- Per le altre ricaviamo la posizione dall'indirizzo con Nominatim
  (OpenStreetMap, gratuito). I risultati restano salvati in
  data/coordinate.json, così ogni indirizzo viene cercato una volta sola.
- Se l'indirizzo manca o non si trova: centro del quartiere, segnato come
  posizione approssimativa.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from pathlib import Path

import requests

from .common import normalizza
from .fonti import CENTRI_QUARTIERI, _distanza_km

CENTRO_BARI = (41.11, 16.87)
NOMINATIM = "https://nominatim.openstreetmap.org/search"
MAX_RICERCHE_PER_CONTROLLO = 20   # Nominatim chiede al massimo 1 richiesta al secondo
GIORNI_PRIMA_DI_RIPROVARE = 7     # per gli indirizzi non trovati

_STRADA = re.compile(r"\b(via|viale|v\.le|piazza|p\.zza|corso|largo|strada|vico|traversa)\b[^,|()]*(?:,\s*\d+\s*/?\s*\w?)?", re.I)


def indirizzo_da_cercare(info: dict) -> str:
    """Indirizzo pulito ("Via Andrea Gabrieli 32"), oppure stringa vuota."""
    for testo in (info.get("indirizzo") or "", info.get("titolo") or ""):
        testo = testo.replace("﻿", "")
        testo = re.sub(r"\s*-\s*Bari\s*\(BA\)\s*$", "", testo, flags=re.I)
        testo = re.sub(r"^\s*Bari\s*,\s*", "", testo, flags=re.I)
        m = _STRADA.search(testo)
        if m:
            strada = re.sub(r"\s+", " ", m.group(0)).strip(" ,")
            if len(strada.split()) >= 2:
                return strada
    return ""


def quartiere_noto(info: dict) -> str:
    testo = normalizza(f"{info.get('zona', '')} {info.get('titolo', '')}")
    testo = re.sub(r"\bs\.\s*pasquale", "san pasquale", testo)
    return next((q for q in CENTRI_QUARTIERI if q in testo), "")


class Posizioni:
    def __init__(self, file: Path, cerca_online: bool = True):
        self.file = file
        self.cerca_online = cerca_online
        self.cache = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.ricerche = 0
        self.sessione = requests.Session()
        # Nominatim chiede un nome che identifichi il programma
        self.sessione.headers["User-Agent"] = "case-alert-bot/1.0 (avvisi case in vendita)"

    def _cerca(self, strada: str):
        chiave = normalizza(strada)
        c = self.cache.get(chiave)
        oggi = date.today()
        if c and (c.get("lat") is not None or
                  c.get("il", "") > (oggi - timedelta(days=GIORNI_PRIMA_DI_RIPROVARE)).isoformat()):
            return (c["lat"], c["lon"]) if c.get("lat") is not None else None
        if not self.cerca_online or self.ricerche >= MAX_RICERCHE_PER_CONTROLLO:
            return None
        self.ricerche += 1
        trovato = None
        try:
            time.sleep(1.1)
            r = self.sessione.get(NOMINATIM, timeout=20, params={
                "q": f"{strada}, Bari, Italia", "format": "json", "limit": 1, "countrycodes": "it"})
            r.raise_for_status()
            dati = r.json()
            if dati:
                lat, lon = float(dati[0]["lat"]), float(dati[0]["lon"])
                if _distanza_km(lat, lon, *CENTRO_BARI) < 8:   # deve essere a Bari
                    trovato = (lat, lon)
        except Exception as e:
            print(f"Posizione non trovata per '{strada}': {e}")
            return None  # errore di rete: riproviamo al prossimo controllo
        self.cache[chiave] = {"lat": trovato[0] if trovato else None,
                              "lon": trovato[1] if trovato else None, "il": oggi.isoformat()}
        return trovato

    def posizione(self, info: dict):
        """(lat, lon, esatta) oppure None."""
        if info.get("lat") and info.get("lon"):
            return float(info["lat"]), float(info["lon"]), True
        strada = indirizzo_da_cercare(info)
        if strada:
            p = self._cerca(strada)
            if p:
                return p[0], p[1], True
        q = quartiere_noto(info)
        if q:
            la, lo, _ = CENTRI_QUARTIERI[q]
            return la, lo, False
        return None

    def salva(self):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1, sort_keys=True),
                             encoding="utf-8")
