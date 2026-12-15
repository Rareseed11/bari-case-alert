"""Pagina web (docs/index.html, pubblicata con GitHub Pages) con tutte le
case segnalate: disponibili, in trattativa, mappa.

Preferite e scartate si salvano nel browser di chi guarda la pagina
(localStorage): ogni telefono ha le sue, e non servono account.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

from .common import Annuncio, normalizza
from .filtri import filtri_base
from .mappa import quartiere_noto
from .notifica import NOMI_FONTI

GIORNI_NEWS = 3              # case segnalate negli ultimi N giorni: etichetta "Nuova" e ordinamento "Nuove prima"
SOGLIA_PREZZO_BUONO = 0.90   # €/mq almeno il 10% sotto la media del quartiere
MIN_CASE_PER_MEDIA = 3       # servono almeno 3 case nel quartiere per fare la media

e = html.escape

def _icona(percorso: str, cls: str = "") -> str:
    return (f'<svg class="ico {cls}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{percorso}</svg>')

ICO_STELLA = _icona('<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z"/>', "stella")
ICO_X = _icona('<path d="M6 6l12 12M18 6L6 18"/>', "x")
ICO_RIPRISTINA = _icona('<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4v5h5"/>', "ripristina")
ICO_MATITA = _icona('<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>')
OPZ_PIANI = "".join(f'<option value="{n}">{n}°</option>' for n in range(1, 16))
ICO_PIN = _icona('<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>')
ICO_GIU = _icona('<path d="M12 5v14M6 13l6 6 6-6"/>')
ICO_SU = _icona('<path d="M12 19V5M6 11l6-6 6 6"/>')
ICO_STELLINA = _icona('<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>')
ICO_ATTENZIONE = _icona('<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17.5v.5"/>')
ICO_MAPPA = _icona('<path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>')
ICO_CASA = _icona('<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/>')


def _euro(n) -> str:
    return f"{n:,.0f} €".replace(",", ".") if n else ""


def _data(iso: str) -> str:
    try:
        return date.fromisoformat(iso[:10]).strftime("%d/%m")
    except (TypeError, ValueError):
        return ""


def _quando(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    return d.strftime("%d/%m alle %H:%M") if "T" in iso else d.strftime("%d/%m")


def _piano(testo: str) -> str:
    """ "5 di 8 con ascensore (piano al" -> "piano 5 di 8"; "3° PIANO" resta così."""
    testo = re.split(r"\s+con\s+|\(", testo)[0].strip(" ,-")
    if not testo:
        return ""
    return testo if "piano" in testo.lower() else f"piano {testo}"


def _rispetta_filtri(chiave: str, info: dict, cfg) -> bool:
    """Ricontrolla i filtri attuali: se cambi config.json la pagina si adegua."""
    if not info:
        return True
    a = Annuncio(fonte=info.get("fonte", chiave.split(":")[0]), id=chiave.split(":", 1)[1],
                 url=info.get("url", ""), titolo=info.get("titolo", ""), zona=info.get("zona", ""),
                 prezzo=info.get("prezzo"), mq=info.get("mq"), locali=info.get("locali"),
                 piano=info.get("piano_n"), ascensore=info.get("ascensore"), testo=info.get("testo", ""))
    return filtri_base(a, cfg)[0]


def _gruppi(stato, cfg) -> list[list[tuple[str, dict]]]:
    """Case segnalate, raggruppando lo stesso immobile pubblicato su più siti."""
    gruppi: dict[str, list] = {}
    for chiave, v in stato["annunci"].items():
        if not (v.get("notificato") or v.get("trattativa")) or v.get("escluso") or not _rispetta_filtri(chiave, v.get("info") or {}, cfg):
            continue
        fp = (v.get("info") or {}).get("impronta") or chiave
        gruppi.setdefault(fp, []).append((chiave, v))
    # dati dal primo annuncio che li ha (alcune case non hanno ancora i dettagli)
    return [sorted(g, key=lambda x: (not x[1].get("info"), x[0])) for g in gruppi.values()]


def _segnalata(gruppo) -> str:
    """Data (e ora, se nota) in cui la casa è stata segnalata la prima volta."""
    return min(v.get("segnalata") or v.get("trovato_il", "") for _, v in gruppo)


def _info(gruppo) -> dict:
    return gruppo[0][1].get("info") or {}


def _eur_mq(i: dict):
    return i["prezzo"] / i["mq"] if i.get("prezzo") and i.get("mq") else None


def _medie_quartieri(gruppi) -> dict[str, float]:
    valori: dict[str, list] = {}
    for g in gruppi:
        i = _info(g)
        q, m = quartiere_noto(i), _eur_mq(i)
        if q and m:
            valori.setdefault(q, []).append(m)
    return {q: sum(v) / len(v) for q, v in valori.items() if len(v) >= MIN_CASE_PER_MEDIA}


def _scheda(gruppo, sezione: str, oggi: date, medie: dict, posizioni, primo_giorno: str = "") -> str:
    chiave, v = gruppo[0]
    i = _info(gruppo)
    fonte = chiave.split(":")[0]
    id_casa = re.sub(r"[^a-z0-9]+", "-", min(k for k, _ in gruppo).lower())
    titolo = i.get("titolo") or f"Annuncio {NOMI_FONTI.get(fonte, fonte)} n. {chiave.split(':', 1)[1]}"
    titolo = titolo.replace("﻿", "").strip()
    segnalata = _segnalata(gruppo)
    disponibile = sezione != "via"
    q = quartiere_noto(i)

    etichette = []
    nuova = False
    if disponibile:
        # "Nuova": segnalata negli ultimi giorni (esclusa la prima infornata)
        try:
            nuova = (oggi - date.fromisoformat(segnalata[:10])).days < GIORNI_NEWS and segnalata[:10] > primo_giorno
        except ValueError:
            pass
        if nuova:
            etichette.append('<span class="tag nuova">Nuova</span>')
    else:
        dal = max(x.get("trattativa", "") for _, x in gruppo)
        etichette.append(f'<span class="tag via">In trattativa · dal {_data(dal)}</span>')

    segnali = []
    iniziale = min((x.get("prezzo_iniziale") or 0 for _, x in gruppo if x.get("prezzo_iniziale")), default=0)
    if i.get("prezzo") and iniziale and i["prezzo"] != iniziale:
        diff = i["prezzo"] - iniziale
        segnali.append(f'<span class="segnale {"giu" if diff < 0 else "su"}">'
                       f'{ICO_GIU if diff < 0 else ICO_SU}{"Ribassata" if diff < 0 else "Aumentata"} di {_euro(abs(diff))} '
                       f'<s>{_euro(iniziale)}</s></span>')
    m = _eur_mq(i)
    if disponibile and m and q in medie and m <= medie[q] * SOGLIA_PREZZO_BUONO:
        sconto = round((1 - m / medie[q]) * 100)
        segnali.append(f'<span class="segnale buono">{ICO_STELLINA}Prezzo buono · €/mq −{sconto}% rispetto a {e(q.title())}</span>')
    mancanti = [x for x, manca in [("piano", not i.get("piano")), ("ascensore", i.get("ascensore") is None)] if manca]
    if disponibile and mancanti:
        segnali.append(f'<span class="segnale verifica">{ICO_ATTENZIONE}Da verificare: <b>{" e ".join(mancanti)}</b></span>')

    dati = [x for x in [f'{i["mq"]} mq' if i.get("mq") else "",
                        f'{i["locali"]} locali' if i.get("locali") else ""] if x]
    # piano e ascensore si possono correggere dal sito (lista condivisa)
    piano_txt = _piano(i.get("piano") or "")
    asc_txt = {True: "ascensore", False: "senza ascensore", None: ""}[i.get("ascensore")]
    zona = (i.get("zona") or "").title() + (" (stimata)" if i.get("zona_stimata") and i.get("zona") else "")
    dove = " · ".join(x for x in [zona, i.get("indirizzo", "")] if x)

    link = []
    for k, x in gruppo:
        xi = x.get("info") or {}
        nome = NOMI_FONTI.get(k.split(":")[0], k.split(":")[0])
        if xi.get("url"):
            cls = "link via" if x.get("non_disponibile") and disponibile else "link"
            link.append(f'<a class="{cls}" href="{e(xi["url"])}" target="_blank" rel="noopener">{e(nome)}</a>')
    foto = (f'<img src="{e(i["foto"])}" alt="" loading="lazy" referrerpolicy="no-referrer" '
            f'onerror="this.remove()">' if i.get("foto") else "")

    pos = posizioni.posizione(i) if posizioni else None
    if pos and not pos[2]:
        # posizione approssimativa (centro del quartiere): spostiamo un po' il
        # puntino, sempre allo stesso modo per la stessa casa, così non si
        # sovrappongono tutti
        h = int(hashlib.md5(id_casa.encode()).hexdigest()[:8], 16)
        ang, r = (h % 360) * math.pi / 180, 0.002 + (h >> 9) % 100 / 100 * 0.004
        pos = (pos[0] + r * math.sin(ang), pos[1] + r * math.cos(ang) * 1.3, False)
    attr_pos = (f' data-lat="{pos[0]:.6f}" data-lon="{pos[1]:.6f}" data-esatta="{1 if pos[2] else 0}"'
                if pos else "")
    foto_html = foto or f'<div class="senza-foto">{ICO_CASA}</div>'
    dati_html = "".join(f"<li>{e(x)}</li>" for x in dati) + "".join(
        f'<li class="{cls}" data-orig="{e(t)}"{"" if t else " hidden"}>{e(t)}</li>'
        for cls, t in [("d-piano", piano_txt), ("d-asc", asc_txt)])
    return f"""
<article class="casa{'' if disponibile else ' venduta'}" id="{id_casa}" data-id="{id_casa}" data-sezione="{sezione}"
  data-zona="{e(q or 'altro')}" data-prezzo="{i.get('prezzo') or 0}" data-eurmq="{round(m) if m else 0}"
  data-data="{e(segnalata)}" data-nuova="{1 if nuova else 0}" data-titolo="{e(titolo[:80])}"
  data-prezzo-testo="{e(_euro(i.get('prezzo')))}"{attr_pos}>
  <div class="foto">{foto_html}<div class="velo"></div>
    <div class="tags">{''.join(etichette)}<span class="tag visita" hidden></span></div>
    <div class="azioni">
      <button class="pref" title="Mi interessa" aria-label="Mi interessa">{ICO_STELLA}</button>
      <button class="scarta" title="Non mi interessa" aria-label="Non mi interessa">{ICO_X}{ICO_RIPRISTINA}</button>
    </div>
    <div class="prezzo-foto"><span class="prezzo">{e(_euro(i.get("prezzo")))}</span><span class="eurmq">{e(_euro(m) + "/mq" if m else "")}</span></div>
  </div>
  <div class="corpo">
    <h3>{e(titolo)}</h3>
    <p class="dove">{ICO_PIN}<span>{e(dove or '?')}</span></p>
    <ul class="dati">{dati_html}</ul>
    {'<div class="segnali">' + ''.join(segnali) + '</div>' if segnali else ''}
    <div class="nota">
      <div class="visita-riga">
        <label>Visita <select class="c-visita"><option value="">—</option><option value="chiamare">Da chiamare</option>
          <option value="fissata">Visita fissata</option><option value="visitata">Visitata</option></select></label>
        <input type="datetime-local" class="c-quando" aria-label="Giorno e ora della visita" hidden>
        <p class="nota-errore visita-errore"></p>
      </div>
      <div class="nota-vista"><p class="nota-testo"></p><span class="nota-autore"></span></div>
      <div class="nota-modifica"><textarea maxlength="1000" rows="3" placeholder="Scrivi una nota, la vedranno tutti quelli della lista"></textarea>
        <p class="nota-errore"></p>
        <div class="nota-tasti"><button class="nota-annulla">Annulla</button><button class="nota-salva">Salva</button></div></div>
      <div class="dati-modifica">
        <label>Piano <select class="c-piano"><option value="">non so</option><option value="0">terra</option>{OPZ_PIANI}</select></label>
        <label>Ascensore <select class="c-asc"><option value="">non so</option><option value="si">sì</option><option value="no">no</option></select></label>
        <p class="nota-errore"></p>
        <div class="nota-tasti"><button class="dati-annulla">Annulla</button><button class="dati-salva nota-salva">Salva</button></div>
      </div>
      <div class="nota-bottoni"><button class="nota-apri">{ICO_MATITA}<span>Aggiungi nota</span></button><button class="dati-apri">{ICO_MATITA}<span>Correggi piano/ascensore</span></button></div>
    </div>
    <div class="piede"><span class="trovata">{_quando(segnalata)}</span><div class="links">{''.join(link)}</div></div>
  </div>
</article>"""


CSS = """
:root {
  --sfondo:#f5f6f8; --carta:#ffffff; --testo:#0f172a; --tenue:#64748b; --linea:#e5e7eb; --morbido:#f1f5f9;
  --accento:#0f766e; --accento-tenue:#ccfbf1; --rosso:#dc2626; --ambra:#b45309; --ambra-tenue:#fef3c7;
  --verde:#15803d; --verde-tenue:#dcfce7; --oro:#f59e0b;
  --ombra:0 1px 2px rgba(15,23,42,.06), 0 8px 24px rgba(15,23,42,.06);
  --raggio:18px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --sfondo:#0b0f14; --carta:#121821; --testo:#e6edf3; --tenue:#8b98a8; --linea:#222c38; --morbido:#1a2230;
    --accento:#2dd4bf; --accento-tenue:#0f3b37; --rosso:#f87171; --ambra:#fbbf24; --ambra-tenue:#3a2c0b;
    --verde:#4ade80; --verde-tenue:#123320; --oro:#fbbf24;
    --ombra:0 1px 2px rgba(0,0,0,.4), 0 8px 24px rgba(0,0,0,.35);
  }
}
* { box-sizing:border-box; }
html { -webkit-text-size-adjust:100%; }
body { margin:0; font:15px/1.5 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; background:var(--sfondo); color:var(--testo);
       -webkit-font-smoothing:antialiased; }
.ico { width:1em; height:1em; flex:none; vertical-align:-.125em; }
header, main { max-width:1180px; margin:auto; padding:0 18px; }
header { padding-top:28px; }
.testata { display:flex; align-items:flex-end; justify-content:space-between; gap:16px; flex-wrap:wrap; }
h1 { margin:0; font-size:2rem; line-height:1.1; font-weight:800; letter-spacing:-.035em; }
h1 span { color:var(--accento); }
.sotto { color:var(--tenue); font-size:.85rem; margin:6px 0 0; }
.lista { margin:0; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
#lista-btn { font:inherit; font-weight:600; font-size:.85rem; padding:8px 14px; border-radius:999px; border:1px solid var(--linea);
             background:var(--carta); color:var(--testo); cursor:pointer; box-shadow:var(--ombra); }
#lista-stato { font-size:.8rem; color:var(--tenue); }
#lista-stato:empty { display:none; }
#lista-stato.ok::before { content:""; display:inline-block; width:7px; height:7px; border-radius:50%; background:var(--verde); margin-right:6px; vertical-align:1px; }
#lista-stato.errore { color:var(--rosso); }
details.mappa { margin-top:20px; background:var(--carta); border-radius:var(--raggio); box-shadow:var(--ombra); overflow:hidden; }
details.mappa summary { padding:14px 18px; cursor:pointer; font-weight:600; display:flex; align-items:center; gap:10px; list-style:none; }
details.mappa summary::-webkit-details-marker { display:none; }
details.mappa summary::after { content:"Apri"; margin-left:auto; font-size:.8rem; font-weight:500; color:var(--tenue); }
details.mappa[open] summary::after { content:"Chiudi"; }
details.mappa summary .ico { color:var(--accento); font-size:1.15rem; }
#mappa { height:400px; }
.legenda { display:flex; flex-wrap:wrap; gap:6px 16px; font-size:.78rem; color:var(--tenue); padding:10px 18px 14px; }
.legenda i { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; vertical-align:0; }
.legenda i.tratt { background:transparent !important; border:2px dashed var(--tenue); }
.barra { position:sticky; top:0; z-index:500; margin:18px -18px 0; padding:10px 18px; display:flex; flex-wrap:wrap; gap:8px 10px; align-items:center;
         background:color-mix(in srgb, var(--sfondo) 78%, transparent); backdrop-filter:saturate(1.6) blur(14px);
         -webkit-backdrop-filter:saturate(1.6) blur(14px); border-bottom:1px solid var(--linea); }
.viste { flex:1 0 100%; display:flex; padding:3px; border-radius:999px; background:var(--morbido); border:1px solid var(--linea); }
.viste button { flex:1; white-space:nowrap; font:inherit; font-size:.82rem; font-weight:600; padding:7px 6px; border:0; border-radius:999px;
                background:transparent; color:var(--tenue); cursor:pointer; transition:background .15s, color .15s; }
.viste button.attivo { background:var(--carta); color:var(--testo); box-shadow:0 1px 3px rgba(15,23,42,.12); }
select { flex:1; min-width:0; font:inherit; font-size:.82rem; font-weight:500; padding:7px 30px 7px 12px; border-radius:999px; border:1px solid var(--linea);
         background:var(--carta) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2364748b' stroke-width='2'%3E%3Cpath d='M6 9l6 6 6-6'/%3E%3C/svg%3E") no-repeat right 10px center/14px;
         color:var(--testo); appearance:none; -webkit-appearance:none; }
h2 { margin:30px 0 14px; font-size:1.05rem; font-weight:700; letter-spacing:-.01em; display:flex; align-items:center; gap:8px; }
h2 .conta { font-size:.75rem; font-weight:600; color:var(--tenue); background:var(--morbido); padding:2px 9px; border-radius:999px; }
.griglia { display:grid; gap:18px; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); }
.casa { background:var(--carta); border-radius:var(--raggio); overflow:hidden; display:flex; flex-direction:column; box-shadow:var(--ombra);
        scroll-margin-top:70px; transition:transform .2s ease, box-shadow .2s ease; }
@media (hover:hover) { .casa:hover { transform:translateY(-2px); box-shadow:0 2px 4px rgba(15,23,42,.06), 0 16px 32px rgba(15,23,42,.1); } }
.casa.evidenzia { outline:3px solid var(--oro); outline-offset:2px; }
.foto { position:relative; aspect-ratio:4/3; background:var(--morbido); }
.foto img { width:100%; height:100%; object-fit:cover; display:block; }
.senza-foto { position:absolute; inset:0; display:grid; place-items:center; color:var(--tenue); font-size:2.4rem; opacity:.5; }
.velo { position:absolute; inset:auto 0 0 0; height:55%; background:linear-gradient(to top, rgba(0,0,0,.62), transparent); pointer-events:none; }
.tags { position:absolute; top:12px; left:12px; display:flex; gap:6px; }
.tag { font-size:.72rem; font-weight:600; padding:4px 10px; border-radius:999px; color:#fff; backdrop-filter:blur(8px); }
.tag.nuova { background:var(--accento); color:#fff; }
.tag.visita { background:rgba(37,99,235,.92); }
.tag.visita.chiamare { background:rgba(180,83,9,.92); }
.tag.visita.visitata { background:rgba(71,85,105,.92); }
.visita-riga { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-bottom:10px; }
.visita-riga label { display:flex; align-items:center; gap:8px; font-size:.88rem; font-weight:500; }
.visita-riga select, .visita-riga input { flex:none; width:auto; font:inherit; font-size:16px; padding:6px 10px; border-radius:10px;
  border:1px solid var(--linea); background:var(--carta); color:var(--testo); }
.visita-riga .nota-errore { flex-basis:100%; margin:0; }
.nota.aperta .visita-riga, .nota.correggi .visita-riga { display:none; }
.viste button[data-vista=visite] { display:none; }
body.connesso .viste button[data-vista=visite] { display:block; }
.tag.via { background:rgba(220,38,38,.9); }
.azioni { position:absolute; top:10px; right:10px; display:flex; gap:8px; }
.azioni button { width:38px; height:38px; border-radius:50%; border:1px solid rgba(255,255,255,.25); display:grid; place-items:center;
                 background:rgba(15,23,42,.35); color:#fff; font-size:1.05rem; cursor:pointer; backdrop-filter:blur(10px); -webkit-backdrop-filter:blur(10px);
                 transition:transform .15s, background .15s; }
.azioni button:active { transform:scale(.92); }
.casa.preferita .pref { background:var(--oro); border-color:var(--oro); color:#1f1300; }
.casa.preferita .pref .stella { fill:currentColor; }
.scarta .ripristina, .casa.scartata .scarta .x { display:none; }
.casa.scartata .scarta .ripristina { display:block; }
.prezzo-foto { position:absolute; left:14px; bottom:12px; right:14px; color:#fff; display:flex; align-items:baseline; gap:8px; flex-wrap:wrap; }
.prezzo { font-size:1.5rem; font-weight:800; letter-spacing:-.03em; text-shadow:0 1px 8px rgba(0,0,0,.25); }
.eurmq { font-size:.8rem; opacity:.85; }
.corpo { padding:14px 16px 16px; display:flex; flex-direction:column; gap:8px; flex:1; }
h3 { margin:0; font-size:.98rem; font-weight:600; line-height:1.35; letter-spacing:-.005em; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.dove { margin:0; color:var(--tenue); font-size:.85rem; display:flex; gap:6px; align-items:flex-start; }
.dove .ico { margin-top:.2em; }
.dati { list-style:none; margin:0; padding:0; display:flex; flex-wrap:wrap; gap:6px; }
.dati li { font-size:.78rem; font-weight:500; background:var(--morbido); padding:4px 9px; border-radius:8px; }
.segnali { display:flex; flex-direction:column; gap:6px; }
.segnale { font-size:.8rem; font-weight:600; display:flex; align-items:center; gap:6px; padding:6px 10px; border-radius:10px; width:fit-content; }
.segnale s { font-weight:400; opacity:.7; }
.segnale.giu, .segnale.buono { color:var(--verde); background:var(--verde-tenue); }
.segnale.su { color:var(--rosso); background:color-mix(in srgb, var(--rosso) 12%, transparent); }
.nota { display:none; margin-top:12px; }
body.connesso .nota { display:block; }
.nota-vista { display:none; background:var(--ambra-tenue); border-radius:12px; padding:10px 12px; margin-bottom:8px; font-size:.88rem; }
.nota.piena .nota-vista { display:block; }
.nota-testo { margin:0; white-space:pre-wrap; overflow-wrap:anywhere; }
.nota-autore { display:block; margin-top:4px; font-size:.75rem; color:var(--tenue); }
.nota-modifica { display:none; }
.nota.aperta .nota-modifica { display:block; }
.nota.aperta .nota-bottoni, .nota.aperta .nota-vista, .nota.correggi .nota-bottoni { display:none; }
.nota-bottoni { display:flex; flex-wrap:wrap; gap:8px; }
.dati-modifica { display:none; background:var(--morbido); border-radius:12px; padding:10px 12px; }
.nota.correggi .dati-modifica { display:block; }
.dati-modifica label { display:flex; align-items:center; justify-content:space-between; gap:10px; font-size:.88rem; font-weight:500; padding:4px 0; }
.dati-modifica select { flex:none; width:auto; min-width:110px; font-size:16px; }
.dati li.corretto { background:var(--accento-tenue); color:var(--accento); }
[hidden] { display:none !important; }
.segnali:not(:has(.segnale:not([hidden]))) { display:none; }
.nota textarea { width:100%; box-sizing:border-box; font:inherit; font-size:16px; padding:10px 12px; border-radius:12px;
                 border:1px solid var(--linea); background:var(--carta); color:var(--testo); resize:vertical; }
.nota-errore { margin:6px 0 0; font-size:.8rem; color:var(--rosso); }
.nota-errore:empty { display:none; }
.nota-tasti { display:flex; gap:8px; justify-content:flex-end; margin-top:8px; }
.nota button { font:inherit; font-size:.82rem; font-weight:600; border-radius:999px; padding:7px 14px; cursor:pointer;
               border:1px solid var(--linea); background:var(--carta); color:var(--testo); }
.nota .nota-salva { background:var(--accento); border-color:var(--accento); color:#fff; }
.nota .nota-apri, .nota .dati-apri { display:inline-flex; align-items:center; gap:6px; color:var(--accento); }
.nota-apri svg, .dati-apri svg { width:15px; height:15px; }
.segnale.verifica { color:var(--ambra); background:var(--ambra-tenue); font-weight:500; }
.piede { margin-top:auto; padding-top:10px; border-top:1px solid var(--linea); display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; }
.trovata { font-size:.75rem; color:var(--tenue); }
.links { display:flex; flex-wrap:wrap; gap:6px; }
.link { text-decoration:none; font-size:.78rem; font-weight:600; color:var(--accento); background:var(--accento-tenue); border-radius:999px; padding:5px 11px; }
.link.via { color:var(--tenue); background:var(--morbido); text-decoration:line-through; }
.venduta .foto img { filter:saturate(.5); }
.venduta .link { color:var(--tenue); background:var(--morbido); }
.vuoto { color:var(--tenue); font-size:.9rem; }
.nascosta { display:none !important; }
#scartate .casa { opacity:.55; }
button.mostra { font:inherit; font-size:.8rem; font-weight:600; color:var(--accento); background:none; border:none; cursor:pointer; padding:0; margin-left:4px; }
footer { max-width:1180px; margin:40px auto 30px; padding:0 18px; color:var(--tenue); font-size:.75rem; }
.leaflet-popup-content { font:13px/1.45 Inter,system-ui,sans-serif; }
"""

JS = """
const LS = { get: k => { try { return new Set(JSON.parse(localStorage.getItem(k) || '[]')); } catch (_) { return new Set(); } },
             set: (k, s) => localStorage.setItem(k, JSON.stringify([...s])) };
let preferite = LS.get('preferite'), scartate = LS.get('scartate');
let zona = 'tutte', ordine = 'prezzo-su', vista = 'tutte';
const carte = [...document.querySelectorAll('.casa')];
const griglie = { disp: document.getElementById('disp'), via: document.getElementById('via'),
                  pref: document.getElementById('pref'), scartate: document.getElementById('scartate') };

function confronta(a, b) {
  const n = (x, k) => Number(x.dataset[k]) || Infinity;
  if (ordine === 'prezzo-su') return n(a, 'prezzo') - n(b, 'prezzo');
  if (ordine === 'prezzo-giu') return (Number(b.dataset.prezzo) || 0) - (Number(a.dataset.prezzo) || 0);
  if (ordine === 'eurmq') return n(a, 'eurmq') - n(b, 'eurmq');
  // "Nuove prima": prima le case degli ultimi giorni, poi tutte dalla più recente
  return (b.dataset.nuova - a.dataset.nuova) || b.dataset.data.localeCompare(a.dataset.data);
}

function disponi() {
  for (const c of carte) {
    const id = c.dataset.id;
    const dove = scartate.has(id) ? 'scartate' : preferite.has(id) ? 'pref' : c.dataset.sezione;
    c.classList.toggle('preferita', preferite.has(id));
    c.classList.toggle('scartata', scartate.has(id));
    c.querySelector('.scarta').title = scartate.has(id) ? 'Rimetti tra le case' : 'Non mi interessa';
    c.classList.toggle('nascosta', (zona !== 'tutte' && c.dataset.zona !== zona)
      || (vista === 'nuove' && c.dataset.nuova !== '1')
      || (vista === 'trattativa' && c.dataset.sezione !== 'via')
      || (vista === 'visite' && !c.dataset.visita));
    griglie[dove].appendChild(c);
  }
  for (const [nome, g] of Object.entries(griglie)) {
    [...g.querySelectorAll('.casa')].sort(confronta).forEach(c => g.appendChild(c));
    const visibili = g.querySelectorAll('.casa:not(.nascosta)').length;
    const conta = document.getElementById('n-' + nome);
    if (conta) conta.textContent = visibili;
    const vuoto = g.querySelector('.vuoto');
    if (vuoto) vuoto.classList.toggle('nascosta', visibili > 0);
  }
  document.getElementById('sez-disp').classList.toggle('nascosta', vista === 'trattativa');
  document.getElementById('sez-via').classList.toggle('nascosta', vista === 'nuove');
  document.getElementById('sez-pref').classList.toggle('nascosta', !griglie.pref.querySelector('.casa'));
  document.getElementById('sez-scartate').classList.toggle('nascosta', !griglie.scartate.querySelector('.casa'));
  aggiornaMappa();
}

document.addEventListener('click', ev => {
  const b = ev.target.closest('button'); if (!b) return;
  const c = b.closest('.casa');
  const modifiche = [];   // [lista, id, aggiungi]: servono anche alla lista condivisa
  const cambia = (lista, set, id, aggiungi) => {
    if (set.has(id) === aggiungi) return;
    aggiungi ? set.add(id) : set.delete(id);
    modifiche.push([lista, id, aggiungi]);
  };
  if (c && b.classList.contains('pref')) {
    const id = c.dataset.id, si = !preferite.has(id);
    cambia('preferite', preferite, id, si);
    if (si) cambia('scartate', scartate, id, false);
  } else if (c && b.classList.contains('scarta')) {
    const id = c.dataset.id, si = !scartate.has(id);
    cambia('scartate', scartate, id, si);
    if (si) cambia('preferite', preferite, id, false);
  } else if (c && b.classList.contains('nota-apri')) {
    const box = c.querySelector('.nota'), ta = box.querySelector('textarea');
    ta.value = (note[c.dataset.id] || {}).t || '';
    box.querySelector('.nota-errore').textContent = '';
    box.classList.add('aperta'); ta.focus();
    return;
  } else if (c && b.classList.contains('dati-apri')) {
    const box = c.querySelector('.nota'), d = dati[c.dataset.id] || {};
    box.querySelector('.c-piano').value = d.piano ?? '';
    box.querySelector('.c-asc').value = d.ascensore ?? '';
    box.querySelector('.dati-modifica .nota-errore').textContent = '';
    box.classList.add('correggi');
    return;
  } else if (c && b.classList.contains('dati-annulla')) {
    c.querySelector('.nota').classList.remove('correggi');
    return;
  } else if (c && b.classList.contains('dati-salva')) {
    const box = c.querySelector('.nota'), errore = box.querySelector('.dati-modifica .nota-errore');
    b.disabled = true; errore.textContent = '';
    window.salvaDati(c.dataset.id, box.querySelector('.c-piano').value, box.querySelector('.c-asc').value)
      .then(esito => {
        b.disabled = false;
        if (esito === true) box.classList.remove('correggi');
        else errore.textContent = esito;
      });
    return;
  } else if (c && b.classList.contains('nota-annulla')) {
    c.querySelector('.nota').classList.remove('aperta');
    return;
  } else if (c && b.classList.contains('nota-salva')) {
    const box = c.querySelector('.nota'), errore = box.querySelector('.nota-errore');
    b.disabled = true; errore.textContent = '';
    window.salvaNota(c.dataset.id, box.querySelector('textarea').value.trim())
      .then(esito => {
        b.disabled = false;
        if (esito === true) box.classList.remove('aperta');
        else errore.textContent = esito;
      });
    return;
  } else if (b.dataset.vista) {
    vista = b.dataset.vista;
    document.querySelectorAll('.viste button').forEach(x => x.classList.toggle('attivo', x === b));
    disponi();
    return;
  } else if (b.classList.contains('mostra')) {
    griglie.scartate.classList.toggle('nascosta');
    b.textContent = griglie.scartate.classList.contains('nascosta') ? 'Mostra' : 'Nascondi';
    return;
  } else return;
  LS.set('preferite', preferite); LS.set('scartate', scartate);
  if (modifiche.length && window.inviaModifiche) window.inviaModifiche(modifiche);
  disponi();
});
// Note sulle case: le vede e le scrive solo chi è entrato con Google
let note = {};
window.applicaNote = x => {
  note = x || {};
  for (const c of carte) {
    const n = note[c.dataset.id], box = c.querySelector('.nota');
    box.classList.toggle('piena', !!n);
    box.querySelector('.nota-testo').textContent = n ? n.t : '';
    box.querySelector('.nota-autore').textContent = n ? [n.da, n.il ? new Date(n.il).toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit' }) : ''].filter(Boolean).join(' · ') : '';
    box.querySelector('.nota-apri span').textContent = n ? 'Modifica nota' : 'Aggiungi nota';
  }
};
// Piano e ascensore corretti a mano da chi è nella lista condivisa: tolgono
// l'avviso "Da verificare"
let dati = {};
window.applicaDati = x => {
  dati = x || {};
  for (const c of carte) {
    const d = dati[c.dataset.id] || {}, chi = d.da ? 'Inserito da ' + d.da : '';
    const metti = (li, testo) => {
      li.classList.toggle('corretto', !!testo);
      li.title = testo ? chi : '';
      li.textContent = testo || li.dataset.orig;
      li.hidden = !li.textContent;
    };
    const lp = c.querySelector('.d-piano'), la = c.querySelector('.d-asc');
    metti(lp, d.piano === '0' ? 'piano terra' : d.piano ? d.piano + '° piano' : '');
    metti(la, d.ascensore === 'si' ? 'ascensore' : d.ascensore === 'no' ? 'senza ascensore' : '');
    const v = c.querySelector('.segnale.verifica');
    if (v) {
      const manca = [lp.hidden && 'piano', la.hidden && 'ascensore'].filter(Boolean);
      v.hidden = !manca.length;
      v.querySelector('b').textContent = manca.join(' e ');
    }
    // stato della visita
    const vi = d.visita || {}, tag = c.querySelector('.tag.visita');
    c.dataset.visita = vi.s || '';
    const quando = vi.s === 'fissata' && vi.quando ? new Date(vi.quando) : null;
    tag.hidden = !vi.s;
    tag.className = 'tag visita ' + (vi.s || '');
    tag.textContent = { chiamare: 'Da chiamare', visitata: 'Visitata', fissata: 'Visita fissata' }[vi.s] || '';
    if (quando && !isNaN(quando)) tag.textContent = 'Visita ' + quando.toLocaleString('it-IT',
      { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    tag.title = vi.da ? 'Inserito da ' + vi.da : '';
    const sel = c.querySelector('.c-visita'), q = c.querySelector('.c-quando');
    if (document.activeElement !== sel) sel.value = vi.s || '';
    if (document.activeElement !== q) q.value = vi.quando || '';
    q.hidden = sel.value !== 'fissata';
  }
  disponi();
};
// Stato della visita: si salva appena si cambia
document.addEventListener('change', ev => {
  const el = ev.target;
  if (!el.matches('.c-visita, .c-quando')) return;
  const c = el.closest('.casa'), sel = c.querySelector('.c-visita'), q = c.querySelector('.c-quando');
  q.hidden = sel.value !== 'fissata';
  const errore = c.querySelector('.visita-errore');
  errore.textContent = '';
  window.salvaVisita(c.dataset.id, sel.value, sel.value === 'fissata' ? q.value : '')
    .then(esito => { if (esito !== true) errore.textContent = esito; });
});
// Chiamata dalla lista condivisa quando arrivano i dati dal database
window.applicaLista = (p, s) => {
  preferite = new Set(p || []); scartate = new Set(s || []);
  LS.set('preferite', preferite); LS.set('scartate', scartate);
  disponi();
};
document.getElementById('zona').addEventListener('change', ev => { zona = ev.target.value; disponi(); });
document.getElementById('ordine').addEventListener('change', ev => { ordine = ev.target.value; disponi(); });

// Mappa (Leaflet + OpenStreetMap)
let mappa = null, livello = null;
function aggiornaMappa() {
  if (!mappa) return;
  livello.clearLayers();
  const punti = [];
  for (const c of carte) {
    if (!c.dataset.lat || c.classList.contains('nascosta') || scartate.has(c.dataset.id)) continue;
    const ll = [Number(c.dataset.lat), Number(c.dataset.lon)];
    const via = c.dataset.sezione === 'via', esatta = c.dataset.esatta === '1';
    const colore = preferite.has(c.dataset.id) ? '#f59e0b' : via ? '#dc2626' : '#0f766e';
    const m = L.circleMarker(ll, { radius: esatta ? 8 : 11, color: colore, weight: 2, fillColor: colore,
                                   fillOpacity: esatta ? 0.75 : 0.15, dashArray: esatta ? null : '4 4' });
    const div = document.createElement('div');
    const t = document.createElement('b'); t.textContent = c.dataset.prezzoTesto; div.appendChild(t);
    div.appendChild(document.createElement('br'));
    div.appendChild(document.createTextNode(c.dataset.titolo + (esatta ? '' : ' (posizione approssimativa)')));
    div.appendChild(document.createElement('br'));
    const a = document.createElement('a'); a.href = '#' + c.id; a.textContent = 'Vedi la scheda';
    a.onclick = () => { c.classList.add('evidenzia'); setTimeout(() => c.classList.remove('evidenzia'), 2500); };
    div.appendChild(a);
    m.bindPopup(div); livello.addLayer(m); punti.push(ll);
  }
  if (punti.length) mappa.fitBounds(punti, { padding: [30, 30], maxZoom: 15 });
}
document.querySelector('details.mappa').addEventListener('toggle', ev => {
  if (!ev.target.open || mappa || typeof L === 'undefined') return;
  mappa = L.map('mappa');
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
              { maxZoom: 19, attribution: '&copy; OpenStreetMap' }).addTo(mappa);
  livello = L.layerGroup().addTo(mappa);
  aggiornaMappa();
});
disponi();
"""


SYNC = r'''
<script type="module">
// Lista condivisa: ognuno entra con il proprio account Google; preferite e
// scartate stanno su Firebase (Firestore) nel documento liste/condivisa.
// Chi può leggerla e modificarla lo decidono le regole di Firestore
// (elenco degli indirizzi email autorizzati, nella console di Firebase).
import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js';
import { getAuth, GoogleAuthProvider, signInWithPopup, signInWithRedirect, getRedirectResult, onAuthStateChanged, signOut }
  from 'https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js';
import { getFirestore, doc, getDoc, setDoc, updateDoc, onSnapshot, arrayUnion, arrayRemove, serverTimestamp, deleteField, FieldPath }
  from 'https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js';
const app = initializeApp(__CONFIG__);
const auth = getAuth(app), db = getFirestore(app);
const rif = doc(db, 'liste', 'condivisa');
const btn = document.getElementById('lista-btn'), stato = document.getElementById('lista-stato');
let attiva = false, stop = null;
const scrivi = (t, errore) => { stato.textContent = t; stato.classList.toggle('errore', !!errore); stato.classList.remove('ok'); };

async function collega(utente) {
  scrivi('Collegamento…');
  try {
    const d = await getDoc(rif);
    const p = [...preferite], s = [...scartate];
    if (!d.exists()) {
      await setDoc(rif, { preferite: p, scartate: s, aggiornato: serverTimestamp() });
    } else if (p.length || s.length) {
      // le scelte già fatte su questo telefono si aggiungono alla lista
      const agg = { aggiornato: serverTimestamp() };
      if (p.length) agg.preferite = arrayUnion(...p);
      if (s.length) agg.scartate = arrayUnion(...s);
      await updateDoc(rif, agg);
    }
    stop = onSnapshot(rif, x => {
      const v = x.data() || {};
      window.applicaLista(v.preferite, v.scartate);
      window.applicaNote(v.note);
      window.applicaDati(v.dati);
      document.body.classList.add('connesso');
      scrivi('Lista condivisa attiva'); stato.classList.add('ok');
    }, () => { document.body.classList.remove('connesso'); scrivi('Lista condivisa non raggiungibile', true); });
    attiva = true;
  } catch (e) {
    console.error(e);
    attiva = false;
    scrivi(e.code === 'permission-denied'
      ? utente.email + ' non è autorizzato: chiedi di essere aggiunto'
      : 'Lista condivisa non raggiungibile', true);
  }
}

// Salva (o cancella, se il testo è vuoto) la nota di una casa
// Salva piano e ascensore corretti a mano ('' = non so)
const nome = u => (u.displayName || u.email).split(' ')[0];
// dati.<casa> = { piano, ascensore, da, il, visita: { s, quando, da, il } }
async function salvaCampi(id, campi) {
  const args = [];
  for (const [k, v] of Object.entries(campi)) args.push(new FieldPath('dati', id, k), v === '' || v == null ? deleteField() : v);
  args.push('aggiornato', serverTimestamp());
  await updateDoc(rif, ...args);
}
window.salvaVisita = async (id, s, quando) => {
  const u = auth.currentUser;
  if (!attiva || !u) return 'Non salvato: devi prima entrare con Google';
  try {
    await salvaCampi(id, { visita: s ? { s, quando: quando || '', da: nome(u), il: Date.now() } : '' });
    return true;
  } catch (e) {
    console.error(e);
    return e.code === 'permission-denied' ? 'Non salvato: le regole di Firebase non lo permettono'
      : 'Non salvato: controlla la connessione e riprova';
  }
};
window.salvaDati = async (id, piano, ascensore) => {
  const u = auth.currentUser;
  if (!attiva || !u) return 'Non salvato: devi prima entrare con Google';
  const chi = piano || ascensore ? nome(u) : '';
  try {
    await salvaCampi(id, { piano, ascensore, da: chi, il: chi ? Date.now() : '' });
    return true;
  } catch (e) {
    console.error(e);
    return e.code === 'permission-denied'
      ? 'Non salvato: le regole di Firebase non lo permettono ancora (vanno aggiornate)'
      : 'Non salvato: controlla la connessione e riprova';
  }
};

window.salvaNota = async (id, testo) => {
  const u = auth.currentUser;
  if (!attiva || !u) return 'Non salvata: devi prima entrare con Google';
  const valore = testo ? { t: testo, da: (u.displayName || u.email).split(' ')[0], il: Date.now() } : deleteField();
  try {
    await updateDoc(rif, new FieldPath('note', id), valore, 'aggiornato', serverTimestamp());
    return true;
  } catch (e) {
    console.error(e);
    return e.code === 'permission-denied'
      ? 'Non salvata: le regole di Firebase non permettono ancora le note (vanno aggiornate)'
      : 'Non salvata: controlla la connessione e riprova';
  }
};

window.inviaModifiche = async modifiche => {
  if (!attiva) return;
  const agg = { aggiornato: serverTimestamp() };
  for (const [lista, id, aggiungi] of modifiche) agg[lista] = aggiungi ? arrayUnion(id) : arrayRemove(id);
  try { await updateDoc(rif, agg); } catch (e) { scrivi('Modifica non salvata online', true); }
};

onAuthStateChanged(auth, utente => {
  if (stop) { stop(); stop = null; }
  attiva = false;
  document.body.classList.remove('connesso');
  window.applicaNote({});
  window.applicaDati({});
  if (utente) {
    btn.textContent = (utente.displayName || utente.email).split(' ')[0] + ' · Esci';
    collega(utente);
  } else {
    btn.textContent = 'Accedi con Google';
    scrivi('per la lista condivisa');
  }
});
getRedirectResult(auth).catch(e => scrivi('Accesso non riuscito', true));

btn.addEventListener('click', async () => {
  if (auth.currentUser) {
    if (confirm('Vuoi uscire? Le preferite resteranno su questo telefono.')) signOut(auth);
    return;
  }
  const google = new GoogleAuthProvider();
  google.setCustomParameters({ prompt: 'select_account' });
  try {
    await signInWithPopup(auth, google);
  } catch (e) {
    if (['auth/popup-blocked', 'auth/operation-not-supported-in-this-environment'].includes(e.code)) signInWithRedirect(auth, google);
    else if (e.code !== 'auth/popup-closed-by-user' && e.code !== 'auth/cancelled-popup-request') scrivi('Accesso non riuscito', true);
  }
});
</script>'''


def scrivi_pagina(stato, cfg, percorso: Path, posizioni=None):
    oggi = date.today()
    disponibili, via = [], []
    for g in _gruppi(stato, cfg):
        if any(v.get("notificato") and not v.get("non_disponibile") and not v.get("trattativa") for _, v in g):
            disponibili.append(g)
        elif any(v.get("trattativa") and not v.get("non_disponibile") for _, v in g):
            # le vendute e quelle tolte dal sito non si mostrano
            via.append(g)

    disponibili.sort(key=_segnalata, reverse=True)
    via.sort(key=lambda g: max(v.get("trattativa", "") for _, v in g), reverse=True)
    # NEWS: le case degli ultimi giorni, esclusa la prima infornata (il primo
    # controllo segnala in un colpo tutte le case già presenti sui siti)
    primo_giorno = min((v.get("trovato_il", "") for v in stato["annunci"].values()), default="")
    medie = _medie_quartieri(disponibili)

    def corpo(gruppi, sezione):
        return "".join(_scheda(g, sezione, oggi, medie, posizioni, primo_giorno) for g in gruppi)

    try:
        agg = datetime.fromisoformat(stato.get("ultimo_controllo", "")).strftime("%d/%m/%Y alle %H:%M")
    except ValueError:
        agg = "?"
    scelta_zone = "".join(f'<option value="{e(normalizza(z))}">{e(z.title())}</option>' for z in cfg["zone"])

    fb = cfg.get("firebase")
    sync = SYNC.replace("__CONFIG__", json.dumps(fb)) if fb else ""
    pulsante_lista = ('<p class="lista"><button id="lista-btn">Accedi con Google</button><span id="lista-stato"></span></p>'
                      ) if fb else ""
    pagina = f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Case a Bari</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<meta name="theme-color" content="#f5f6f8" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0b0f14" media="(prefers-color-scheme: dark)">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" defer></script>
<style>{CSS}</style>
</head>
<body>
<header>
  <div class="testata">
    <div><h1>Case a <span>Bari</span></h1><p class="sotto">Aggiornata il {e(agg)}</p></div>
    {pulsante_lista}
  </div>
  <details class="mappa"><summary>{ICO_MAPPA}Mappa delle case</summary><div id="mappa"></div>
    <div class="legenda"><span><i style="background:#0f766e"></i>Disponibile</span><span><i style="background:#f59e0b"></i>Preferita</span>
      <span><i style="background:#dc2626"></i>In trattativa</span><span><i class="tratt"></i>Posizione approssimativa</span></div>
  </details>
</header>
<main>
  <div class="barra">
    <div class="viste" role="tablist">
      <button data-vista="tutte" class="attivo">Tutte</button><button data-vista="nuove">Nuove</button><button data-vista="trattativa">In trattativa</button><button data-vista="visite">Visite</button>
    </div>
    <select id="zona" aria-label="Quartiere"><option value="tutte">Tutti i quartieri</option>{scelta_zone}</select>
    <select id="ordine" aria-label="Ordina">
      <option value="prezzo-su">Prezzo più basso</option>
      <option value="prezzo-giu">Prezzo più alto</option>
      <option value="eurmq">€/mq più basso</option>
      <option value="nuove">Nuove prima</option>
    </select>
  </div>
  <section id="sez-pref" class="nascosta">
    <h2>Preferite <span class="conta" id="n-pref">0</span></h2>
    <div class="griglia" id="pref"></div>
  </section>
  <section id="sez-disp">
  <h2>Case disponibili <span class="conta" id="n-disp">{len(disponibili)}</span></h2>
  <div class="griglia" id="disp">{corpo(disponibili, "disp")}<p class="vuoto">Nessuna casa.</p></div>
  </section>
  <section id="sez-via">
  <h2>In trattativa <span class="conta" id="n-via">{len(via)}</span></h2>
  <div class="griglia" id="via">{corpo(via, "via")}<p class="vuoto">Nessuna casa in trattativa.</p></div>
  </section>
  <section id="sez-scartate" class="nascosta">
    <h2>Scartate <span class="conta" id="n-scartate">0</span> <button class="mostra">Mostra</button></h2>
    <div class="griglia nascosta" id="scartate"></div>
  </section>
</main>
<footer>Annunci raccolti da Tecnocasa, Professionecasa, RE/MAX, Gabetti, Vistocasa, Icona Casa e Immobiliare.it.</footer>
<script>{JS}</script>{sync}
</body>
</html>
"""
    percorso.parent.mkdir(exist_ok=True)
    percorso.write_text(pagina, encoding="utf-8")
