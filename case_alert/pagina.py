"""Pagina web (docs/index.html, pubblicata con GitHub Pages) con tutte le
case segnalate: quelle ancora disponibili e quelle non più disponibili."""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from pathlib import Path

from .common import Annuncio
from .filtri import filtri_base
from .notifica import NOMI_FONTI

GIORNI_NON_DISPONIBILI = 30  # per quanto tempo mostrare le case non più disponibili
GIORNI_NUOVA = 1             # per quanti giorni una casa ha l'etichetta "Nuova" (1 = solo oggi)
GIORNI_NEWS = 3              # case segnalate negli ultimi N giorni: sezione NEWS in cima

e = html.escape


def _euro(n) -> str:
    return f"{n:,.0f} €".replace(",", ".") if n else ""


def _data(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d/%m")
    except (TypeError, ValueError):
        return ""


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
        if not v.get("notificato") or not _rispetta_filtri(chiave, v.get("info") or {}, cfg):
            continue
        fp = (v.get("info") or {}).get("impronta") or chiave
        gruppi.setdefault(fp, []).append((chiave, v))
    return list(gruppi.values())


def _segnalata(gruppo) -> str:
    """Data (e ora, se nota) in cui la casa è stata segnalata la prima volta."""
    return min(v.get("segnalata") or v.get("trovato_il", "") for _, v in gruppo)


def _quando(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    return d.strftime("%d/%m alle %H:%M") if "T" in iso else d.strftime("%d/%m")


def _scheda(gruppo, disponibile: bool, oggi: date) -> str:
    # dati dal primo annuncio che li ha (alcune case non hanno ancora i dettagli)
    gruppo = sorted(gruppo, key=lambda x: (not x[1].get("info"), x[0]))
    chiave, v = gruppo[0]
    i = v.get("info") or {}
    fonte = chiave.split(":")[0]
    titolo = i.get("titolo") or f"Annuncio {NOMI_FONTI.get(fonte, fonte)} n. {chiave.split(':', 1)[1]}"
    trovata = _segnalata(gruppo)[:10]

    etichette = []
    if disponibile:
        try:
            if (oggi - date.fromisoformat(trovata)).days < GIORNI_NUOVA:
                etichette.append('<span class="tag nuova">Nuova</span>')
        except ValueError:
            pass
    else:
        motivo = v.get("motivo") or "non più disponibile"
        etichette.append(f'<span class="tag via">{e(motivo.capitalize())} · {_data(v.get("non_disponibile", ""))}</span>')

    dati = [x for x in [f'{i["mq"]} mq' if i.get("mq") else "",
                        f'{i["locali"]} locali' if i.get("locali") else "",
                        f'piano {i["piano"]}' if i.get("piano") else "",
                        {True: "ascensore", False: "senza ascensore", None: "ascensore ?"}[i.get("ascensore")]] if x]
    zona = (i.get("zona") or "").title() + (" (stimata)" if i.get("zona_stimata") and i.get("zona") else "")
    dove = " · ".join(x for x in [zona, i.get("indirizzo", "")] if x)
    prezzo = _euro(i.get("prezzo"))
    mq_prezzo = _euro(i["prezzo"] / i["mq"]) + "/mq" if i.get("prezzo") and i.get("mq") else ""

    link = []
    for k, x in gruppo:
        xi = x.get("info") or {}
        nome = NOMI_FONTI.get(k.split(":")[0], k.split(":")[0])
        if xi.get("url"):
            cls = "link via" if x.get("non_disponibile") and disponibile else "link"
            link.append(f'<a class="{cls}" href="{e(xi["url"])}" target="_blank" rel="noopener">{e(nome)}</a>')
    foto = (f'<img src="{e(i["foto"])}" alt="" loading="lazy" referrerpolicy="no-referrer" '
            f'onerror="this.remove()">' if i.get("foto") else "")
    return f"""
<article class="casa{'' if disponibile else ' venduta'}">
  <div class="foto">{foto}<div class="tags">{''.join(etichette)}</div></div>
  <div class="testo">
    <div class="prezzo">{e(prezzo)} <small>{e(mq_prezzo)}</small></div>
    <h3>{e(titolo)}</h3>
    <p class="dove">📍 {e(dove or '?')}</p>
    <p class="dati">{e(' · '.join(dati))}</p>
    <p class="trovata">Segnalata il {_quando(_segnalata(gruppo))}</p>
    <div class="links">{''.join(link)}</div>
  </div>
</article>"""


def scrivi_pagina(stato, cfg, percorso: Path):
    oggi = date.today()
    limite = (oggi - timedelta(days=GIORNI_NON_DISPONIBILI)).isoformat()
    disponibili, via = [], []
    for g in _gruppi(stato, cfg):
        if any(not v.get("non_disponibile") for _, v in g):
            disponibili.append(g)
        elif max(v.get("non_disponibile", "") for _, v in g) >= limite:
            via.append(g)

    def ordine(g):  # dalla più recente; a parità, per zona e prezzo
        i = next((v["info"] for _, v in g if v.get("info")), {})
        return (_segnalata(g), "~" + (i.get("zona") or "").lower(), -(i.get("prezzo") or 0))

    disponibili.sort(key=ordine, reverse=True)
    # NEWS: le case degli ultimi giorni, esclusa la prima infornata (il primo
    # controllo segnala in un colpo tutte le case già presenti sui siti)
    primo_giorno = min((v.get("trovato_il", "") for v in stato["annunci"].values()), default="")
    da = (oggi - timedelta(days=GIORNI_NEWS - 1)).isoformat()
    news = [g for g in disponibili if _segnalata(g)[:10] >= da and _segnalata(g)[:10] > primo_giorno]
    altre = [g for g in disponibili if g not in news]
    via.sort(key=lambda g: max(v.get("non_disponibile", "") for _, v in g), reverse=True)

    filtri = (f'{", ".join(z.title() for z in cfg["zone"])} · fino a {_euro(cfg["prezzo_max"])} · '
              f'almeno {cfg["mq_min"]} mq e {cfg["locali_min"]} locali · dal {cfg.get("piano_minimo", 1)}° piano'
              f'{", non ultimo piano" if cfg.get("escludi_ultimo_piano") else ""}'
              f'{", con ascensore" if cfg.get("richiedi_ascensore") else ""}')
    try:
        agg = datetime.fromisoformat(stato.get("ultimo_controllo", "")).strftime("%d/%m/%Y alle %H:%M")
    except ValueError:
        agg = "?"

    corpo_via = "".join(_scheda(g, False, oggi) for g in via) or '<p class="vuoto">Nessuna.</p>'
    corpo_news = "".join(_scheda(g, True, oggi) for g in news) or \
        f'<p class="vuoto">Nessuna casa nuova negli ultimi {GIORNI_NEWS} giorni.</p>'
    corpo_disp = "".join(_scheda(g, True, oggi) for g in altre) or '<p class="vuoto">Nessuna casa al momento.</p>'
    pagina = f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Case a Bari</title>
<style>
:root {{ --sfondo:#f4f4f1; --carta:#fff; --testo:#1d1d1b; --tenue:#6b6b66; --verde:#1f7a4d; --rosso:#b3261e; --bordo:#e2e2dc; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --sfondo:#161615; --carta:#22221f; --testo:#ecece8; --tenue:#a3a39c; --verde:#4cc38a; --rosso:#ff8a80; --bordo:#34342f; }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; background:var(--sfondo); color:var(--testo); }}
header, main {{ max-width:1100px; margin:auto; padding:12px 16px; }}
h1 {{ margin:8px 0 4px; font-size:1.6rem; }}
.sotto {{ color:var(--tenue); font-size:.9rem; margin:0; }}
h2 {{ margin:20px 0 12px; font-size:1.2rem; }}
h2 span {{ color:var(--tenue); font-weight:normal; }}
.griglia {{ display:grid; gap:14px; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); }}
.casa {{ background:var(--carta); border:1px solid var(--bordo); border-radius:12px; overflow:hidden; display:flex; flex-direction:column; }}
.foto {{ position:relative; aspect-ratio:4/3; background:var(--bordo); }}
.foto img {{ width:100%; height:100%; object-fit:cover; display:block; }}
.tags {{ position:absolute; top:8px; left:8px; display:flex; gap:6px; }}
.tag {{ font-size:.75rem; font-weight:600; padding:3px 8px; border-radius:99px; color:#fff; }}
.tag.nuova {{ background:var(--verde); }}
.tag.via {{ background:var(--rosso); }}
.testo {{ padding:12px 14px 14px; display:flex; flex-direction:column; gap:4px; flex:1; }}
.prezzo {{ font-size:1.35rem; font-weight:700; }}
.prezzo small {{ font-size:.8rem; font-weight:normal; color:var(--tenue); }}
h3 {{ margin:0; font-size:1rem; font-weight:600; }}
.testo p {{ margin:0; font-size:.92rem; }}
.dove, .trovata {{ color:var(--tenue); }}
.trovata {{ font-size:.8rem !important; }}
.links {{ margin-top:auto; padding-top:8px; display:flex; flex-wrap:wrap; gap:6px; }}
.link {{ text-decoration:none; font-size:.85rem; font-weight:600; color:var(--verde); border:1px solid var(--verde); border-radius:8px; padding:4px 10px; }}
.link.via {{ color:var(--tenue); border-color:var(--bordo); text-decoration:line-through; }}
.venduta {{ opacity:.75; }}
.venduta img {{ filter:grayscale(1); }}
.venduta .link {{ color:var(--tenue); border-color:var(--bordo); }}
.vuoto {{ color:var(--tenue); }}
</style>
</head>
<body>
<header>
  <h1>🏠 Case a Bari</h1>
  <p class="sotto">Aggiornata il {e(agg)} · si aggiorna ogni ora dalle 7 alle 23</p>
  <p class="sotto">{e(filtri)}</p>
</header>
<main>
  <h2>🆕 NEWS <span>(ultimi {GIORNI_NEWS} giorni: {len(news)})</span></h2>
  <div class="griglia">{corpo_news}</div>
  <h2>🟢 Disponibili <span>({len(altre)})</span></h2>
  <div class="griglia">{corpo_disp}</div>
  <h2>🔴 Non più disponibili <span>({len(via)}, ultimi {GIORNI_NON_DISPONIBILI} giorni)</span></h2>
  <div class="griglia">{corpo_via}</div>
</main>
</body>
</html>
"""
    percorso.parent.mkdir(exist_ok=True)
    percorso.write_text(pagina, encoding="utf-8")
