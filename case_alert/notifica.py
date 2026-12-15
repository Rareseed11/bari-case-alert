"""Invio dei messaggi su Telegram."""
from __future__ import annotations

import html
import os
import time

import requests

from .common import Annuncio

NOMI_FONTI = {
    "tecnocasa": "Tecnocasa", "professionecasa": "Professionecasa", "remax": "RE/MAX",
    "gabetti": "Gabetti", "vistocasa": "Vistocasa", "iconacasa": "Icona Casa",
    "immobiliare": "Immobiliare.it", "idealista": "Idealista",
}


def formatta(gruppo: list[Annuncio]) -> str:
    """Un messaggio per immobile; se è su più siti, i link vengono raggruppati."""
    a = gruppo[0]
    e = html.escape
    righe = [f"🏠 <b>{e(a.titolo or 'Nuovo annuncio')}</b>"]
    dove = " · ".join(x for x in [a.zona.title() + (" (stimata)" if a.zona_stimata and a.zona else ""), a.indirizzo] if x)
    if dove:
        righe.append(f"📍 {e(dove)}")
    dati = []
    if a.prezzo:
        dati.append(f"💶 {a.prezzo:,.0f} €".replace(",", "."))
    if a.mq:
        dati.append(f"{a.mq} mq")
    if a.locali:
        dati.append(f"{a.locali} locali")
    if a.prezzo and a.mq:
        dati.append(f"{a.prezzo / a.mq:,.0f} €/mq".replace(",", "."))
    if dati:
        righe.append(" · ".join(dati))
    piano = a.piano_testo or ("?" if a.piano is None else str(a.piano))
    asc = {True: "sì", False: "no", None: "?"}[a.ascensore]
    righe.append(f"🏢 Piano: {e(piano)} · Ascensore: {asc}")
    avvisi = []
    if a.piano is None:
        avvisi.append("piano da verificare")
    if a.ascensore is None:
        avvisi.append("ascensore da verificare")
    if avvisi:
        righe.append("⚠️ " + ", ".join(avvisi))
    for x in gruppo:
        righe.append(f'🔗 <a href="{e(x.url)}">{NOMI_FONTI.get(x.fonte, x.fonte)}</a>')
    return "\n".join(righe)


def invia_telegram(testo: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("--- (Telegram non configurato, stampo il messaggio) ---")
        print(testo)
        print()
        return False
    for tentativo in range(3):
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": testo, "parse_mode": "HTML",
                  "disable_web_page_preview": "false"},
            timeout=30,
        )
        if r.status_code == 429:  # troppi messaggi: Telegram dice quanto aspettare
            time.sleep(r.json().get("parameters", {}).get("retry_after", 5))
            continue
        if not r.ok:
            print("Errore Telegram:", r.status_code, r.text[:200])
        time.sleep(1)
        return r.ok
    return False
