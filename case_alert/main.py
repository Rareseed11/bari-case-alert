"""Punto di ingresso: legge tutte le fonti, filtra, deduplica e notifica.

Uso:
    python -m case_alert.main               controllo normale (notifica i nuovi)
    python -m case_alert.main --prova       mostra tutti gli annunci che oggi
                                            passano i filtri, senza salvare nulla
    python -m case_alert.main --inizializza segna come già visti tutti gli
                                            annunci attuali, senza notificare
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .common import Annuncio, leggi_dettaglio_generico, nuova_sessione, scarica, soup
from .email_avvisi import leggi_email
from .filtri import filtri_base, filtri_piano, impronta, parola_esclusa
from .fonti import FONTI, stato_vendita
from .ocr import foto_non_disponibile
from .notifica import formatta, invia_telegram
from .mappa import Posizioni
from .pagina import scrivi_pagina

RADICE = Path(__file__).resolve().parent.parent
FILE_STATO = RADICE / "data" / "visti.json"
FONTI_EMAIL = {"immobiliare", "idealista"}
FONTI_PIANO_IN_SCHEDA = {"tecnocasa", "professionecasa", "iconacasa"}
FONTI_STATO_IN_SCHEDA = {"professionecasa"}
MAX_TENTATIVI = 3
GIORNI_MEMORIA = 120  # dopo quanto dimenticare un annuncio non più presente
# Dopo quanti controlli di fila senza l'annuncio sul sito una casa già
# segnalata viene data per non più disponibile (evita falsi allarmi se un
# sito per una volta mostra un elenco incompleto).
# cambia quando cambia il modo di riconoscere vendute/trattative: le case in
# trattativa vengono ricontrollate subito invece di aspettare il giorno dopo
VERSIONE_VERIFICA = 2
ASSENZE_PER_AVVISO = 3


def carica_stato():
    if FILE_STATO.exists():
        return json.loads(FILE_STATO.read_text(encoding="utf-8"))
    return None


def salva_stato(stato):
    FILE_STATO.parent.mkdir(exist_ok=True)
    oggi = date.today()
    limite = (oggi - timedelta(days=GIORNI_MEMORIA)).isoformat()
    stato["annunci"] = {k: v for k, v in stato["annunci"].items() if v.get("visto_il", "") >= limite}
    validi = set(stato["annunci"])
    stato["impronte"] = {k: v for k, v in stato["impronte"].items() if v in validi}
    FILE_STATO.write_text(json.dumps(stato, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def scrivi_elenco(gruppi: dict[str, list[Annuncio]]):
    """Salva in elenco-prova.md una tabella con gli annunci trovati."""
    from .notifica import NOMI_FONTI
    righe = ["# Annunci che oggi passano i filtri", "",
             f"Generato il {datetime.now():%d/%m/%Y %H:%M} — {len(gruppi)} immobili", "",
             "| Zona | Prezzo | Mq | Locali | Piano | Ascensore | Link |",
             "|---|---:|---:|---:|---|---|---|"]
    ordinati = sorted(gruppi.values(), key=lambda g: (g[0].zona.lower(), g[0].prezzo or 0))
    for g in ordinati:
        a = g[0]
        link = " ".join(f"[{NOMI_FONTI.get(x.fonte, x.fonte)}]({x.url})" for x in g)
        asc = {True: "sì", False: "no", None: "?"}[a.ascensore]
        zona = (a.zona or "?").title() + (" (stimata)" if a.zona_stimata else "")
        righe.append(f"| {zona} | {a.prezzo:,} € | {a.mq or '?'} | {a.locali or '?'} | "
                     f"{(a.piano_testo or '?').replace('|', ' ')[:20]} | {asc} | {link} |".replace(",", "."))
    (RADICE / "elenco-prova.md").write_text("\n".join(righe) + "\n", encoding="utf-8")


def _leggi_fonte(nome, cfg):
    if nome == "email":
        return leggi_email(cfg)
    return FONTI[nome](nuova_sessione(), cfg)


def raccogli(cfg) -> tuple[list[Annuncio], dict[str, str]]:
    """Legge tutte le fonti in parallelo: ogni sito riceve comunque una
    richiesta alla volta, con una pausa tra l'una e l'altra."""
    tutti, errori = [], {}
    nomi = cfg["siti_attivi"]
    with ThreadPoolExecutor(max_workers=len(nomi)) as pool:
        futuri = {nome: pool.submit(_leggi_fonte, nome, cfg) for nome in nomi}
    for nome in nomi:  # ordine fisso, per risultati ripetibili
        try:
            trovati = futuri[nome].result()
            print(f"{nome}: {len(trovati)} annunci letti")
            if not trovati and nome != "email":
                errori[nome] = "nessun annuncio letto (il sito potrebbe essere cambiato)"
            tutti.extend(trovati)
        except Exception as e:  # una fonte rotta non deve fermare le altre
            traceback.print_exception(e)
            errori[nome] = f"{type(e).__name__}: {e}"[:200]
    return tutti, errori


def valuta(a: Annuncio, cfg, sessione) -> tuple[bool, str]:
    if a.fonte in FONTI_EMAIL:
        # La ricerca salvata sul portale può essere più larga dei nostri
        # filtri: applichiamo quelli che si possono controllare con i dati
        # dell'email (prezzo, mq, locali, zona, aste...). Piano e ascensore
        # nell'email non ci sono.
        return filtri_base(a, cfg)
    ok, motivo = filtri_base(a, cfg)
    if not ok:
        return ok, motivo
    trattativa = a.trattativa
    if not a.dettaglio_letto:
        # la scheda si legge sempre: piano, ascensore, stato e la descrizione
        # completa (es. "nuda proprietà", "immobile all'asta")
        try:
            html = scarica(sessione, a.url).text
        except Exception as e:
            print(f"Scheda non letta, riprovo al prossimo controllo: {a.url} ({e})")
            return None, "scheda non letta"
        parola = parola_esclusa(soup(html).get_text(" ", strip=True), cfg)
        if parola:
            return False, f"descrizione con '{parola}'"
        if a.fonte in FONTI_STATO_IN_SCHEDA:
            stato_scheda = scheda_stato(html)
            if stato_scheda == "venduta":
                return False, "venduta"
            trattativa = trattativa or stato_scheda == "trattativa"
        leggi_dettaglio_generico(a, html)
        if a.piano is None and a.fonte in FONTI_PIANO_IN_SCHEDA:
            # questi siti indicano sempre il piano: se manca, la pagina non è
            # stata caricata bene
            print(f"Piano non trovato, riprovo al prossimo controllo: {a.url}")
            return None, "piano non trovato nella scheda"
    ok, motivo = filtri_piano(a, cfg, finale=True)
    if not ok:
        return ok, motivo
    # Le case in trattativa non si scartano: vanno nella sezione "In
    # trattativa" del sito (senza messaggio Telegram) e si ricontrollano ogni
    # giorno. Le vendute invece si scartano.
    # Ultimo controllo, solo per chi ha superato tutti i filtri: la scritta
    # "VENDUTO" / "IN TRATTATIVA" sulla prima foto. Si legge anche quando il
    # sito dice "in trattativa": a volte la foto è più aggiornata (VENDUTO).
    scritta = scritta_sulla_foto(a, cfg, sessione)
    if scritta and scritta_venduta(scritta):
        print(f"Scritta '{scritta}' sulla foto: scarto {a.url}")
        return False, f"foto con scritta {scritta}"
    if scritta or trattativa:
        print(f"In trattativa: {a.url}")
        return "trattativa", "in trattativa"
    return True, ""


def scritta_venduta(scritta: str) -> bool:
    """La scritta letta sulla foto indica una casa venduta (non in trattativa)."""
    return "ND" in scritta or "AGGIUDIC" in scritta


def scheda_stato(html: str) -> str:
    """Professionecasa: una foto della galleria dell'annuncio (di solito la
    prima) si chiama "TRATTATIVA IN CORSO.png", "VENDUTO.jpg"...
    Restituisce 'venduta', 'trattativa' o ''."""
    galleria = soup(html).select_one(".owl-carousel-lista-immobili")
    return stato_vendita(*(foto.get("alt") for foto in (galleria.find_all("img") if galleria else [])))


def scritta_sulla_foto(a: Annuncio, cfg, sessione) -> str:
    if not (cfg.get("leggi_scritte_sulla_foto", True) and a.foto):
        return ""
    try:
        return foto_non_disponibile(a.foto, sessione)
    except Exception as e:  # se l'OCR non va, non blocchiamo l'annuncio
        print(f"Foto non letta ({a.url}): {e}")
        return ""


def info_annuncio(a: Annuncio) -> dict:
    """Quanto serve per scrivere, in futuro, l'avviso "non più disponibile"."""
    return {"fonte": a.fonte, "url": a.url, "titolo": a.titolo, "zona": a.zona,
            "zona_stimata": a.zona_stimata, "indirizzo": a.indirizzo, "prezzo": a.prezzo,
            "mq": a.mq, "locali": a.locali, "piano": a.piano_testo, "ascensore": a.ascensore,
            "foto": a.foto, "impronta": impronta(a), "piano_n": a.piano, "testo": a.testo[:300],
            "lat": a.lat, "lon": a.lon}


def unisci_info(vecchie: dict, nuove: dict) -> dict:
    """Dati aggiornati dall'elenco del sito, senza perdere quelli letti nella
    scheda (piano, ascensore...) che nell'elenco non ci sono."""
    return {k: (vecchie.get(k) if nuove.get(k) in (None, "") else nuove[k])
            for k in set(vecchie) | set(nuove)}


def leggi_scheda(a: Annuncio, sessione) -> str:
    try:
        return scarica(sessione, a.url).text
    except Exception as e:
        print(f"Scheda non letta ({a.url}): {e}")
        return ""


def ancora_disponibile(a: Annuncio, cfg, sessione, html: str = "") -> str:
    """Ricontrolla una casa già segnalata e ancora sul sito. Restituisce il
    motivo se ora risulta venduta o in trattativa, altrimenti stringa vuota."""
    stato_scheda = scheda_stato(html) if a.fonte in FONTI_STATO_IN_SCHEDA and html else ""
    scritta = scritta_sulla_foto(a, cfg, sessione)
    if stato_scheda == "venduta" or (scritta and scritta_venduta(scritta)):
        return "venduta"  # "venduta" vince su "in trattativa"
    if stato_scheda or scritta:
        return "in trattativa"
    return ""


def controlla_case_segnalate(stato, presenti: dict[str, Annuncio], errori, cfg, sessione, oggi):
    """Segna come non più disponibili le case già segnalate che sono sparite
    dal sito per qualche controllo di fila, o sulla cui foto è comparsa la
    scritta VENDUTO / TRATTATIVA (ricontrollata una volta al giorno).
    Quelle in trattativa passano nella sezione "In trattativa" del sito; le
    altre spariscono dalla pagina."""
    for chiave, v in stato["annunci"].items():
        fonte = chiave.split(":")[0]
        if not (v.get("notificato") or v.get("trattativa")) or v.get("non_disponibile") or fonte in FONTI_EMAIL:
            continue
        if fonte not in cfg["siti_attivi"] or fonte in errori:
            continue  # il sito oggi non ha risposto: non possiamo dire nulla
        a = presenti.get(chiave)
        motivo = ""
        if a is not None and v.get("trattativa"):
            v["assente"] = 0
            continue  # le case in trattativa si ricontrollano in esegui()
        if a is not None:
            v["assente"] = 0
            vecchie = v.get("info") or {}
            # prezzo di quando è stata segnalata: per mostrare i ribassi
            v.setdefault("prezzo_iniziale", vecchie.get("prezzo") or v.get("prezzo"))
            parole = "|".join(cfg.get("parole_escluse", []))
            giornaliero = v.get("ricontrollato_il") != oggi
            if giornaliero or v.get("parole_controllate") != parole:
                # una volta al giorno, o se è cambiato l'elenco delle parole
                # escluse: rileggiamo la scheda
                html = leggi_scheda(a, sessione)
                if html:
                    if not (vecchie.get("piano") or a.piano_testo) or \
                            a.ascensore is None and vecchie.get("ascensore") is None:
                        leggi_dettaglio_generico(a, html)
                    parola = parola_esclusa(soup(html).get_text(" ", strip=True), cfg)
                    if parola:
                        print(f"Descrizione con '{parola}': tolgo dalla pagina {chiave}")
                        v["escluso"] = parola
                    else:
                        v.pop("escluso", None)
                    v["parole_controllate"] = parole
                if giornaliero:
                    v["ricontrollato_il"] = oggi
                    motivo = ancora_disponibile(a, cfg, sessione, html)
            v["info"] = unisci_info(vecchie, info_annuncio(a))
        else:
            v["assente"] = v.get("assente", 0) + 1
            if v["assente"] >= ASSENZE_PER_AVVISO:
                motivo = "tolta dal sito"
        if motivo == "in trattativa":
            print(f"In trattativa: {chiave}")
            v["trattativa"] = oggi
        elif motivo:
            print(f"Non più disponibile ({motivo}): {chiave}")
            v["non_disponibile"] = oggi
            v["motivo"] = motivo
            v.pop("trattativa", None)


def segna_trattativa(v: dict, a: Annuncio, oggi: str):
    v.update(prezzo=a.prezzo, trattativa=v.get("trattativa") or oggi, ricontrollato_il=oggi, assente=0,
             verifica=VERSIONE_VERIFICA,
             info=unisci_info(v.get("info") or {}, info_annuncio(a)))
    v.pop("non_disponibile", None)
    v.pop("motivo", None)


def esegui(modo: str):
    cfg = json.loads((RADICE / "config.json").read_text(encoding="utf-8"))
    stato = carica_stato()
    primo_avvio = stato is None
    if primo_avvio:
        stato = {"annunci": {}, "impronte": {}, "errori_consecutivi": {}}
    oggi = date.today().isoformat()
    # prima le case in trattativa finivano tra le "non più disponibili"
    for v in stato["annunci"].values():
        if v.get("non_disponibile") and v.get("motivo") == "in trattativa":
            v["trattativa"] = v.pop("non_disponibile")
            v.pop("motivo")
    # una volta sola: cerca le case in trattativa tra quelle già scartate
    cerca_trattative = modo == "normale" and not primo_avvio and not stato.get("trattative_cercate")

    annunci, errori = raccogli(cfg)
    sessione = nuova_sessione()

    da_notificare: list[Annuncio] = []
    trattative = 0
    for a in annunci:
        prec = stato["annunci"].get(a.chiave)
        if modo != "prova" and prec is not None:
            prec["visto_il"] = oggi
            if prec.get("trattativa"):
                # una volta al giorno: è ancora in trattativa, venduta o di nuovo libera?
                if prec.get("ricontrollato_il") == oggi and prec.get("verifica") == VERSIONE_VERIFICA:
                    continue
                ok, motivo = valuta(a, cfg, sessione)
                if ok is None:
                    continue  # scheda non letta: si riprova al prossimo controllo
                if ok == "trattativa":
                    segna_trattativa(prec, a, oggi)
                    continue
                prec.pop("trattativa")
                prec["ricontrollato_il"] = oggi
                if ok:
                    print(f"Non più in trattativa: {a.chiave}")
                    prec.update(notificato=True, prezzo=a.prezzo)
                    a.note.append("✅ non è più in trattativa")
                    da_notificare.append(a)
                else:
                    print(f"Tolta dalle case in trattativa ({motivo}): {a.chiave}")
                    prec.update(non_disponibile=oggi, motivo=motivo)
                continue
            ribasso = prec.get("prezzo") and a.prezzo and a.prezzo < prec["prezzo"]
            if not ribasso:
                if cerca_trattative and not prec.get("notificato") and not prec.get("non_disponibile") \
                        and a.fonte not in FONTI_EMAIL:
                    ok, _ = valuta(a, cfg, sessione)
                    if ok == "trattativa":
                        segna_trattativa(prec, a, oggi)
                        trattative += 1
                continue
            # prezzo sceso: lo rivalutiamo, potrebbe ora rientrare nel budget
            a.note.append(f"📉 prezzo ribassato da {prec['prezzo']:,} €".replace(",", "."))
            if prec.get("notificato") and a.prezzo <= cfg["prezzo_max"]:
                prec["prezzo"] = a.prezzo
                da_notificare.append(a)
                continue
        if modo == "inizializza":
            ok = False
        else:
            ok, motivo = valuta(a, cfg, sessione)
            if ok is None:
                riprova = stato.setdefault("riprova", {})
                riprova[a.chiave] = riprova.get(a.chiave, 0) + 1
                if riprova[a.chiave] < MAX_TENTATIVI:
                    continue  # non lo memorizziamo: verrà riprovato
                ok = False  # dopo 3 tentativi lo scartiamo
            stato.get("riprova", {}).pop(a.chiave, None)
        stato["annunci"][a.chiave] = {"prezzo": a.prezzo, "visto_il": oggi,
                                      "trovato_il": (prec or {}).get("trovato_il", oggi),
                                      "notificato": ok is True}
        if ok == "trattativa":
            segna_trattativa(stato["annunci"][a.chiave], a, oggi)
            trattative += 1
        elif ok:
            da_notificare.append(a)

    # Deduplica: stesso immobile su più siti => un solo messaggio
    # (stesso prezzo, mq e piano: appartamenti dello stesso palazzo su piani
    # diversi restano separati)
    gruppi: dict[str, list[Annuncio]] = {}
    for a in da_notificare:
        fp = impronta(a) or a.chiave
        gruppi.setdefault(fp, []).append(a)

    if modo == "prova":
        scrivi_elenco(gruppi)

    inviati = 0
    for fp, gruppo in gruppi.items():
        gia_visto = stato["impronte"].get(fp)
        if modo != "prova" and gia_visto and gia_visto not in {g.chiave for g in gruppo} and not any(g.note for g in gruppo):
            print(f"Duplicato di {gia_visto}: {[g.chiave for g in gruppo]}")
            continue
        stato["impronte"][fp] = gruppo[0].chiave
        testo = formatta(gruppo)
        note = [n for g in gruppo for n in g.note if n.startswith(("📉", "✅"))]
        if note:
            testo = note[0] + "\n" + testo
        if modo == "prova":
            print(testo + "\n")
        else:
            invia_telegram(testo)
            for g in gruppo:  # serve per la pagina web
                v = stato["annunci"].get(g.chiave)
                if v is not None:
                    v.setdefault("prezzo_iniziale", g.prezzo)
                    v.update(info=unisci_info(v.get("info") or {}, info_annuncio(g)),
                             ricontrollato_il=oggi, assente=0)
                    v.setdefault("segnalata", datetime.now().isoformat(timespec="minutes"))
                    v.pop("non_disponibile", None)
                    v.pop("motivo", None)
                    v.pop("trattativa", None)
        inviati += 1

    if modo == "normale" and not primo_avvio:
        controlla_case_segnalate(stato, {a.chiave: a for a in annunci}, errori, cfg, sessione, oggi)

    # Avviso se una fonte fallisce per 3 controlli di fila
    for nome in cfg["siti_attivi"]:
        n = stato["errori_consecutivi"].get(nome, 0)
        n = n + 1 if nome in errori else 0
        stato["errori_consecutivi"][nome] = n
        if n == 3 and modo == "normale":
            invia_telegram(f"⚠️ <b>{nome}</b> non funziona da 3 controlli: {errori[nome]}")

    print(f"\n{len(annunci)} annunci letti, {inviati} da notificare, {trattative} nuove in trattativa. "
          f"Errori: {errori or 'nessuno'}")
    if cerca_trattative:
        stato["trattative_cercate"] = oggi
    if modo != "prova":
        stato["ultimo_controllo"] = datetime.now().isoformat(timespec="seconds")
        salva_stato(stato)
    if modo == "normale":
        posizioni = Posizioni(RADICE / "data" / "coordinate.json")
        scrivi_pagina(stato, cfg, RADICE / "docs" / "index.html", posizioni)
        posizioni.salva()
    if primo_avvio and modo == "normale":
        print("Primo avvio: tutti gli annunci attuali sono stati notificati e memorizzati.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--prova", action="store_true")
    p.add_argument("--inizializza", action="store_true")
    args = p.parse_args()
    modo = "prova" if args.prova else "inizializza" if args.inizializza else "normale"
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    esegui(modo)


if __name__ == "__main__":
    main()
