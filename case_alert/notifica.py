"""Invio dei messaggi su Telegram."""
from __future__ import annotations

import html
import json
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


def invia_telegram(testo: str, rispondi_a: int | None = None) -> int | None:
    """Invia il messaggio. Restituisce il suo numero (message_id), oppure
    None se l'invio non è riuscito. Con rispondi_a il messaggio viene
    mandato come risposta a un messaggio precedente."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("--- (Telegram non configurato, stampo il messaggio) ---")
        print(testo)
        print()
        return None
    dati = {"chat_id": chat_id, "text": testo, "parse_mode": "HTML",
            "disable_web_page_preview": "false"}
    if rispondi_a:
        # se il messaggio originale è stato cancellato, invia comunque
        dati["reply_parameters"] = json.dumps({"message_id": rispondi_a,
                                               "allow_sending_without_reply": True})
    for tentativo in range(3):
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data=dati, timeout=30)
        if r.status_code == 429:  # troppi messaggi: Telegram dice quanto aspettare
            time.sleep(r.json().get("parameters", {}).get("retry_after", 5))
            continue
        time.sleep(1)
        if not r.ok:
            print("Errore Telegram:", r.status_code, r.text[:200])
            return None
        return r.json().get("result", {}).get("message_id")
    return None


def formatta_non_disponibile(info: dict, motivo: str) -> str:
    """Avviso per una casa già segnalata che non è più disponibile."""
    e = html.escape
    sito = NOMI_FONTI.get(info.get("fonte", ""), info.get("fonte", ""))
    righe = [f"❌ <b>Non più disponibile</b>: {e(motivo)}"]
    descr = " · ".join(x for x in [info.get("titolo", ""), info.get("zona", "").title(),
                                   info.get("indirizzo", "")] if x)
    if info.get("prezzo"):
        descr += f" · {info['prezzo']:,.0f} €".replace(",", ".")
    if descr:
        righe.append(e(descr))
    if info.get("url"):
        righe.append(f'🔗 <a href="{e(info["url"])}">{e(sito)}</a>')
    return "\n".join(righe)
