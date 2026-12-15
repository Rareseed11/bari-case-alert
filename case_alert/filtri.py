"""Applicazione dei filtri di config.json agli annunci."""
from __future__ import annotations

import re

from .common import Annuncio, normalizza

# Quartieri di Bari confinanti o comunque non richiesti: se il sito indica uno
# di questi (e nessuno dei quartieri voluti) l'annuncio viene scartato.
QUARTIERI_NON_VOLUTI = [
    "carrassi", "santa caterina", "san giorgio", "torre a mare", "murat",
    "madonnella", "liberta", "san paolo", "carbonara", "stanic", "palese",
    "santo spirito", "fesca", "san girolamo", "marconi", "san cataldo",
    "borgo antico", "citta vecchia", "umbertina", "ceglie", "loseto",
    "san nicola", "catino", "macchie",
]
# Fonti i cui elenchi coprono già solo i quartieri voluti: se il quartiere non
# è indicato, l'annuncio viene tenuto.
# (Per le email: la ricerca salvata sul portale è già limitata alla zona.)
FONTI_GIA_PER_QUARTIERE = {"tecnocasa", "professionecasa", "remax", "immobiliare", "idealista"}


def zona_ok(a: Annuncio, zone_volute: list[str]) -> bool:
    testo = normalizza(f"{a.zona} {a.titolo}")
    if any(z in testo for z in zone_volute):
        return True
    if a.fonte == "vistocasa":
        # i titoli sono del tipo "Bari San Pasquale - ..." oppure "Modugno ..."
        return False
    zona = normalizza(a.zona)
    if zona and any(q in zona for q in QUARTIERI_NON_VOLUTI):
        return False
    if a.fonte == "iconacasa" or a.fonte == "gabetti":
        return False  # zona nota e non tra quelle volute (o fuori dai raggi)
    return a.fonte in FONTI_GIA_PER_QUARTIERE


def _per_parole(testo: str) -> str:
    # tutti gli apostrofi uguali ("all’asta" = "all'asta"), spazi singoli
    return normalizza(re.sub(r"[’‘`´]", "'", testo or ""))


def parola_esclusa(testo: str, cfg: dict) -> str:
    """La prima delle parole_escluse di config.json presente nel testo,
    oppure stringa vuota."""
    t = _per_parole(testo)
    return next((p for p in cfg.get("parole_escluse", []) if _per_parole(p) in t), "")


def filtri_base(a: Annuncio, cfg: dict) -> tuple[bool, str]:
    """Filtri che si possono applicare con i soli dati dell'elenco."""
    if a.prezzo is None:
        return False, "prezzo non indicato"
    if a.prezzo > cfg["prezzo_max"]:
        return False, f"prezzo {a.prezzo}"
    if a.mq is not None and a.mq < cfg["mq_min"]:
        return False, f"{a.mq} mq"
    if a.locali is not None and a.locali < cfg["locali_min"]:
        return False, f"{a.locali} locali"
    if not zona_ok(a, [normalizza(z) for z in cfg["zone"]]):
        return False, f"zona '{a.zona}'"
    parola = parola_esclusa(f"{a.titolo} {a.testo}", cfg)
    if parola:
        return False, f"contiene '{parola}'"
    esito = filtri_piano(a, cfg, finale=False)
    if not esito[0]:
        return esito
    return True, ""


def filtri_piano(a: Annuncio, cfg: dict, finale: bool = True) -> tuple[bool, str]:
    """Piano e ascensore. Con finale=False scarta solo i casi certi
    (prima di aver letto la pagina di dettaglio)."""
    piano_minimo = cfg.get("piano_minimo", 1)
    if a.piano is not None and a.piano < piano_minimo:
        return False, f"piano {a.piano_testo or a.piano}"
    if cfg.get("escludi_ultimo_piano") and a.ultimo_piano:
        return False, "ultimo piano"
    if cfg.get("richiedi_ascensore") and a.ascensore is False:
        return False, "senza ascensore"
    if finale:
        # Piano non indicato (o "multipiano", "più livelli"): potrebbe essere
        # un piano terra, quindi l'annuncio viene scartato.
        if a.piano is None:
            return False, "piano sconosciuto"
        if cfg.get("richiedi_ascensore") and a.ascensore is None \
                and not cfg.get("notifica_se_ascensore_sconosciuto", True):
            return False, "ascensore sconosciuto"
    return True, ""


def impronta(a: Annuncio) -> str:
    """Identifica lo stesso immobile pubblicato su siti diversi.

    Usa prezzo (arrotondato a 1.000 €) e superficie: due annunci nella stessa
    zona con stesso prezzo e stessi mq sono quasi sempre la stessa casa.
    """
    if a.prezzo is None or a.mq is None:
        return ""
    fp = f"{round(a.prezzo / 1000)}k-{a.mq}mq"
    return fp if a.piano is None else f"{fp}-p{a.piano}"
