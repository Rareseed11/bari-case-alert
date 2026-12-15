"""Pagina web (docs/index.html, pubblicata con GitHub Pages) con tutte le
case segnalate: NEWS, disponibili, non più disponibili, mappa.

Preferite e scartate si salvano nel browser di chi guarda la pagina
(localStorage): ogni telefono ha le sue, e non servono account.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from .common import Annuncio, normalizza
from .filtri import filtri_base
from .mappa import quartiere_noto
from .notifica import NOMI_FONTI

GIORNI_NON_DISPONIBILI = 30  # per quanto tempo mostrare le case non più disponibili
GIORNI_NUOVA = 1             # per quanti giorni una casa ha l'etichetta "Nuova" (1 = solo oggi)
GIORNI_NEWS = 3              # case segnalate negli ultimi N giorni: sezione NEWS in cima
SOGLIA_PREZZO_BUONO = 0.90   # €/mq almeno il 10% sotto la media del quartiere
MIN_CASE_PER_MEDIA = 3       # servono almeno 3 case nel quartiere per fare la media

e = html.escape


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
        if not v.get("notificato") or v.get("escluso") or not _rispetta_filtri(chiave, v.get("info") or {}, cfg):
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


def _scheda(gruppo, sezione: str, oggi: date, medie: dict, posizioni) -> str:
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
    if disponibile:
        try:
            if (oggi - date.fromisoformat(segnalata[:10])).days < GIORNI_NUOVA:
                etichette.append('<span class="tag nuova">Nuova</span>')
        except ValueError:
            pass
    else:
        motivo = v.get("motivo") or "non più disponibile"
        etichette.append(f'<span class="tag via">{e(motivo.capitalize())} · {_data(v.get("non_disponibile", ""))}</span>')

    segnali = []
    iniziale = min((x.get("prezzo_iniziale") or 0 for _, x in gruppo if x.get("prezzo_iniziale")), default=0)
    if i.get("prezzo") and iniziale and i["prezzo"] != iniziale:
        diff = i["prezzo"] - iniziale
        segnali.append(f'<span class="segnale {"giu" if diff < 0 else "su"}">'
                       f'{"📉 Ribassata" if diff < 0 else "📈 Aumentata"} di {_euro(abs(diff))} '
                       f'<s>{_euro(iniziale)}</s></span>')
    m = _eur_mq(i)
    if disponibile and m and q in medie and m <= medie[q] * SOGLIA_PREZZO_BUONO:
        sconto = round((1 - m / medie[q]) * 100)
        segnali.append(f'<span class="segnale buono">💰 Prezzo buono: €/mq {sconto}% sotto la media di {e(q.title())}</span>')
    mancanti = [x for x, manca in [("piano", not i.get("piano")), ("ascensore", i.get("ascensore") is None)] if manca]
    if disponibile and mancanti:
        segnali.append(f'<span class="segnale verifica">⚠️ Da verificare: {" e ".join(mancanti)}</span>')

    dati = [x for x in [f'{i["mq"]} mq' if i.get("mq") else "",
                        f'{i["locali"]} locali' if i.get("locali") else "",
                        _piano(i.get("piano") or ""),
                        {True: "ascensore", False: "senza ascensore", None: ""}[i.get("ascensore")]] if x]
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
    return f"""
<article class="casa{'' if disponibile else ' venduta'}" id="{id_casa}" data-id="{id_casa}" data-sezione="{sezione}"
  data-zona="{e(q or 'altro')}" data-prezzo="{i.get('prezzo') or 0}" data-eurmq="{round(m) if m else 0}"
  data-data="{e(segnalata)}" data-titolo="{e(titolo[:80])}" data-prezzo-testo="{e(_euro(i.get('prezzo')))}"{attr_pos}>
  <div class="foto">{foto}<div class="tags">{''.join(etichette)}</div>
    <div class="azioni"><button class="pref" title="Mi interessa" aria-label="Mi interessa">☆</button><button class="scarta" title="Non mi interessa" aria-label="Non mi interessa">✕</button></div>
  </div>
  <div class="testo">
    <div class="prezzo">{e(_euro(i.get("prezzo")))} <small>{e(_euro(m) + "/mq" if m else "")}</small></div>
    <h3>{e(titolo)}</h3>
    <p class="dove">📍 {e(dove or '?')}</p>
    <p class="dati">{e(' · '.join(dati))}</p>
    {''.join(segnali)}
    <p class="trovata">Segnalata il {_quando(segnalata)}</p>
    <div class="links">{''.join(link)}</div>
  </div>
</article>"""


CSS = """
:root { --sfondo:#f4f4f1; --carta:#fff; --testo:#1d1d1b; --tenue:#6b6b66; --verde:#1f7a4d; --rosso:#b3261e;
        --giallo:#8a6100; --bordo:#e2e2dc; --oro:#e0a100; }
@media (prefers-color-scheme: dark) {
  :root { --sfondo:#161615; --carta:#22221f; --testo:#ecece8; --tenue:#a3a39c; --verde:#4cc38a; --rosso:#ff8a80;
          --giallo:#f0c050; --bordo:#34342f; --oro:#f5c542; }
}
* { box-sizing:border-box; }
body { margin:0; font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; background:var(--sfondo); color:var(--testo); }
header, main { max-width:1100px; margin:auto; padding:12px 16px; }
h1 { margin:8px 0 4px; font-size:1.6rem; }
.sotto { color:var(--tenue); font-size:.9rem; margin:0; }
h2 { margin:22px 0 12px; font-size:1.2rem; }
h2 span { color:var(--tenue); font-weight:normal; }
.barra { position:sticky; top:0; z-index:500; background:var(--sfondo); padding:8px 0; display:flex; gap:8px; align-items:center; border-bottom:1px solid var(--bordo); }
.chips { display:flex; gap:6px; overflow-x:auto; flex:1; scrollbar-width:none; }
.chips::-webkit-scrollbar { display:none; }
.chip { flex:none; }
.chip { font:inherit; font-size:.85rem; padding:5px 11px; border-radius:99px; border:1px solid var(--bordo); background:var(--carta); color:var(--testo); cursor:pointer; }
.chip.attivo { background:var(--testo); color:var(--sfondo); border-color:var(--testo); }
select { flex:none; font:inherit; font-size:.85rem; padding:5px 8px; border-radius:8px; border:1px solid var(--bordo); background:var(--carta); color:var(--testo); }
details.mappa { margin-top:14px; background:var(--carta); border:1px solid var(--bordo); border-radius:12px; overflow:hidden; }
details.mappa summary { padding:10px 14px; cursor:pointer; font-weight:600; }
#mappa { height:380px; }
.legenda { font-size:.8rem; color:var(--tenue); padding:6px 14px 10px; }
.griglia { display:grid; gap:14px; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); }
.casa { background:var(--carta); border:1px solid var(--bordo); border-radius:12px; overflow:hidden; display:flex; flex-direction:column; scroll-margin-top:64px; }
.casa.evidenzia { outline:3px solid var(--oro); }
.foto { position:relative; aspect-ratio:4/3; background:var(--bordo); }
.foto img { width:100%; height:100%; object-fit:cover; display:block; }
.tags { position:absolute; top:8px; left:8px; display:flex; gap:6px; }
.tag { font-size:.75rem; font-weight:600; padding:3px 8px; border-radius:99px; color:#fff; }
.tag.nuova { background:var(--verde); }
.tag.via { background:var(--rosso); }
.azioni { position:absolute; top:8px; right:8px; display:flex; gap:6px; }
.azioni button { width:36px; height:36px; border-radius:50%; border:none; background:rgba(0,0,0,.55); color:#fff; font-size:1.1rem; cursor:pointer; }
.casa.preferita .pref { background:var(--oro); color:#000; }
.testo { padding:12px 14px 14px; display:flex; flex-direction:column; gap:4px; flex:1; }
.prezzo { font-size:1.35rem; font-weight:700; }
.prezzo small { font-size:.8rem; font-weight:normal; color:var(--tenue); }
h3 { margin:0; font-size:1rem; font-weight:600; }
.testo p { margin:0; font-size:.92rem; }
.dove, .trovata { color:var(--tenue); }
.trovata { font-size:.8rem !important; }
.segnale { font-size:.85rem; font-weight:600; }
.segnale s { font-weight:normal; color:var(--tenue); }
.segnale.giu, .segnale.buono { color:var(--verde); }
.segnale.su { color:var(--rosso); }
.segnale.verifica { color:var(--giallo); font-weight:normal; }
.links { margin-top:auto; padding-top:8px; display:flex; flex-wrap:wrap; gap:6px; }
.link { text-decoration:none; font-size:.85rem; font-weight:600; color:var(--verde); border:1px solid var(--verde); border-radius:8px; padding:4px 10px; }
.link.via { color:var(--tenue); border-color:var(--bordo); text-decoration:line-through; }
.venduta { opacity:.75; }
.venduta img { filter:grayscale(1); }
.venduta .link { color:var(--tenue); border-color:var(--bordo); }
.vuoto { color:var(--tenue); }
.nascosta { display:none !important; }
.lista { margin:10px 0 0; display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
#lista-stato.errore { color:var(--rosso); }
#scartate .casa { opacity:.6; }
button.mostra { font:inherit; color:var(--tenue); background:none; border:none; text-decoration:underline; cursor:pointer; padding:0; }
"""

JS = """
const LS = { get: k => { try { return new Set(JSON.parse(localStorage.getItem(k) || '[]')); } catch (_) { return new Set(); } },
             set: (k, s) => localStorage.setItem(k, JSON.stringify([...s])) };
let preferite = LS.get('preferite'), scartate = LS.get('scartate');
let zona = 'tutte', ordine = 'recenti';
const carte = [...document.querySelectorAll('.casa')];
const griglie = { news: document.getElementById('news'), disp: document.getElementById('disp'), via: document.getElementById('via'),
                  pref: document.getElementById('pref'), scartate: document.getElementById('scartate') };

function confronta(a, b) {
  const n = (x, k) => Number(x.dataset[k]) || Infinity;
  if (ordine === 'prezzo-su') return n(a, 'prezzo') - n(b, 'prezzo');
  if (ordine === 'prezzo-giu') return (Number(b.dataset.prezzo) || 0) - (Number(a.dataset.prezzo) || 0);
  if (ordine === 'eurmq') return n(a, 'eurmq') - n(b, 'eurmq');
  return b.dataset.data.localeCompare(a.dataset.data);
}

function disponi() {
  for (const c of carte) {
    const id = c.dataset.id;
    const dove = scartate.has(id) ? 'scartate' : preferite.has(id) ? 'pref' : c.dataset.sezione;
    c.classList.toggle('preferita', preferite.has(id));
    c.querySelector('.pref').textContent = preferite.has(id) ? '★' : '☆';
    c.querySelector('.scarta').textContent = scartate.has(id) ? '↺' : '✕';
    c.querySelector('.scarta').title = scartate.has(id) ? 'Rimetti tra le case' : 'Non mi interessa';
    c.classList.toggle('nascosta', zona !== 'tutte' && c.dataset.zona !== zona);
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
  } else if (b.dataset.zona) {
    zona = b.dataset.zona;
    document.querySelectorAll('.chip[data-zona]').forEach(x => x.classList.toggle('attivo', x === b));
  } else if (b.classList.contains('mostra')) {
    griglie.scartate.classList.toggle('nascosta');
    b.textContent = griglie.scartate.classList.contains('nascosta') ? 'mostra' : 'nascondi';
    return;
  } else return;
  LS.set('preferite', preferite); LS.set('scartate', scartate);
  if (modifiche.length && window.inviaModifiche) window.inviaModifiche(modifiche);
  disponi();
});
// Chiamata dalla lista condivisa quando arrivano i dati dal database
window.applicaLista = (p, s) => {
  preferite = new Set(p || []); scartate = new Set(s || []);
  LS.set('preferite', preferite); LS.set('scartate', scartate);
  disponi();
};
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
    const colore = preferite.has(c.dataset.id) ? '#e0a100' : via ? '#b3261e' : '#1f7a4d';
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
// Lista condivisa: preferite e scartate salvate su Firebase (Firestore) nel
// documento liste/<codice>. Il codice lo sceglie chi usa la lista e resta nel
// browser: non è scritto nella pagina.
import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js';
import { getFirestore, doc, getDoc, setDoc, updateDoc, onSnapshot, arrayUnion, arrayRemove, serverTimestamp }
  from 'https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js';
const db = getFirestore(initializeApp(__CONFIG__));
const btn = document.getElementById('lista-btn'), stato = document.getElementById('lista-stato');
let rif = null, stop = null;
const scrivi = (t, errore) => { stato.textContent = t; stato.classList.toggle('errore', !!errore); };

async function collega(codice) {
  if (stop) stop();
  rif = doc(db, 'liste', codice);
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
      scrivi('👥 Lista condivisa attiva');
    }, e => scrivi('⚠️ Lista condivisa non raggiungibile', true));
    localStorage.setItem('codice-lista', codice);
    btn.textContent = '👥 Lista condivisa ✓';
  } catch (e) {
    console.error(e);
    scrivi('⚠️ Codice non valido o lista non raggiungibile', true);
    rif = null;
  }
}

window.inviaModifiche = async modifiche => {
  if (!rif) return;
  const agg = { aggiornato: serverTimestamp() };
  for (const [lista, id, aggiungi] of modifiche) agg[lista] = aggiungi ? arrayUnion(id) : arrayRemove(id);
  try { await updateDoc(rif, agg); } catch (e) { scrivi('⚠️ Modifica non salvata online', true); }
};

btn.addEventListener('click', async () => {
  const attuale = localStorage.getItem('codice-lista');
  if (attuale && rif) {
    const scelta = prompt('Lista condivisa attiva.\n\nScrivi 1 per invitare qualcuno (copia il link con il codice)\nScrivi 2 per scollegare questo telefono', '1');
    if (scelta === '1') {
      const link = location.origin + location.pathname + '#lista=' + encodeURIComponent(attuale);
      if (navigator.share) navigator.share({ title: 'Case a Bari', text: 'La nostra lista di case', url: link }).catch(() => {});
      else { await navigator.clipboard.writeText(link); alert('Link copiato: mandalo solo a chi deve vedere la lista.'); }
    } else if (scelta === '2') {
      if (stop) stop(); rif = null; localStorage.removeItem('codice-lista');
      btn.textContent = '👥 Lista condivisa'; scrivi('');
    }
    return;
  }
  const codice = (prompt('Codice della lista condivisa (almeno 12 caratteri, uguale per tutti quelli che la usano):', '') || '').trim();
  if (!codice) return;
  if (codice.length < 12) { alert('Il codice deve avere almeno 12 caratteri.'); return; }
  collega(codice);
});

// collegamento automatico: da un link di invito (#lista=...) o dal codice già salvato
const dalLink = new URLSearchParams(location.hash.slice(1)).get('lista');
if (dalLink && dalLink.length >= 12) {
  history.replaceState(null, '', location.pathname);   // il codice non resta nella barra degli indirizzi
  collega(dalLink);
} else if (localStorage.getItem('codice-lista')) {
  collega(localStorage.getItem('codice-lista'));
}
</script>'''


def scrivi_pagina(stato, cfg, percorso: Path, posizioni=None):
    oggi = date.today()
    limite = (oggi - timedelta(days=GIORNI_NON_DISPONIBILI)).isoformat()
    disponibili, via = [], []
    for g in _gruppi(stato, cfg):
        if any(not v.get("non_disponibile") for _, v in g):
            disponibili.append(g)
        elif max(v.get("non_disponibile", "") for _, v in g) >= limite:
            via.append(g)

    disponibili.sort(key=_segnalata, reverse=True)
    via.sort(key=lambda g: max(v.get("non_disponibile", "") for _, v in g), reverse=True)
    # NEWS: le case degli ultimi giorni, esclusa la prima infornata (il primo
    # controllo segnala in un colpo tutte le case già presenti sui siti)
    primo_giorno = min((v.get("trovato_il", "") for v in stato["annunci"].values()), default="")
    da = (oggi - timedelta(days=GIORNI_NEWS - 1)).isoformat()
    news = [g for g in disponibili if da <= _segnalata(g)[:10] and _segnalata(g)[:10] > primo_giorno]
    altre = [g for g in disponibili if g not in news]
    medie = _medie_quartieri(disponibili)

    def corpo(gruppi, sezione):
        return "".join(_scheda(g, sezione, oggi, medie, posizioni) for g in gruppi)

    try:
        agg = datetime.fromisoformat(stato.get("ultimo_controllo", "")).strftime("%d/%m/%Y alle %H:%M")
    except ValueError:
        agg = "?"
    chip_zone = "".join(f'<button class="chip" data-zona="{e(normalizza(z))}">{e(z.title())}</button>'
                        for z in cfg["zone"])

    fb = cfg.get("firebase")
    sync = SYNC.replace("__CONFIG__", json.dumps(fb)) if fb else ""
    pulsante_lista = ('<p class="lista"><button id="lista-btn" class="chip">👥 Lista condivisa</button> '
                      '<span id="lista-stato" class="sotto"></span></p>') if fb else ""
    pagina = f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Case a Bari</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" defer></script>
<style>{CSS}</style>
</head>
<body>
<header>
  <h1>🏠 Case a Bari</h1>
  <p class="sotto">Aggiornata il {e(agg)}</p>
  {pulsante_lista}
  <details class="mappa"><summary>🗺️ Mappa delle case</summary><div id="mappa"></div>
    <div class="legenda">🟢 disponibile · 🟡 preferita · 🔴 non più disponibile · cerchio tratteggiato = posizione approssimativa (centro del quartiere)</div>
  </details>
</header>
<main>
  <div class="barra">
    <div class="chips"><button class="chip attivo" data-zona="tutte">Tutte</button>{chip_zone}</div>
    <select id="ordine" aria-label="Ordina">
      <option value="recenti">Più recenti</option>
      <option value="prezzo-su">Prezzo più basso</option>
      <option value="prezzo-giu">Prezzo più alto</option>
      <option value="eurmq">€/mq più basso</option>
    </select>
  </div>
  <section id="sez-pref" class="nascosta">
    <h2>⭐ Preferite <span>(<span id="n-pref">0</span>)</span></h2>
    <div class="griglia" id="pref"></div>
  </section>
  <h2>🆕 NEWS <span>(ultimi {GIORNI_NEWS} giorni: <span id="n-news">{len(news)}</span>)</span></h2>
  <div class="griglia" id="news">{corpo(news, "news")}<p class="vuoto">Nessuna casa nuova negli ultimi {GIORNI_NEWS} giorni.</p></div>
  <h2>🟢 Disponibili <span>(<span id="n-disp">{len(altre)}</span>)</span></h2>
  <div class="griglia" id="disp">{corpo(altre, "disp")}<p class="vuoto">Nessuna casa.</p></div>
  <h2>🔴 Non più disponibili <span>(<span id="n-via">{len(via)}</span>, ultimi {GIORNI_NON_DISPONIBILI} giorni)</span></h2>
  <div class="griglia" id="via">{corpo(via, "via")}<p class="vuoto">Nessuna.</p></div>
  <section id="sez-scartate" class="nascosta">
    <h2>✕ Scartate <span>(<span id="n-scartate">0</span>)</span> <button class="mostra">mostra</button></h2>
    <div class="griglia nascosta" id="scartate"></div>
  </section>
</main>
<script>{JS}</script>{sync}
</body>
</html>
"""
    percorso.parent.mkdir(exist_ok=True)
    percorso.write_text(pagina, encoding="utf-8")
