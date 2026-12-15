# Avvisi case in vendita a Bari

Controlla ogni ora i nuovi annunci di case in vendita e ti manda un messaggio
su **Telegram** quando ne esce uno che rispetta i tuoi filtri.

**Filtri attuali** (si cambiano in [`config.json`](config.json)):
vendita · Poggiofranco, Picone, Japigia, San Pasquale, Mungivacca ·
max 230.000 € · almeno 70 mq · almeno 3 locali · dal 1° piano in su (niente
terra, rialzato, seminterrato) e non ultimo piano · con ascensore · niente
case vendute (quelle in trattativa vanno solo nel sito).

## Da dove prende gli annunci

| Sito | Come | Note |
|---|---|---|
| Tecnocasa | pagine per quartiere | piano e ascensore dalla scheda dell'annuncio |
| Professionecasa | pagine per quartiere | |
| RE/MAX | pagine per quartiere | |
| Gabetti | elenco di Bari | quartiere dalla descrizione o **stimato dalla posizione** sulla mappa |
| Vistocasa | elenco completo | quartiere dal titolo ("Bari San Pasquale - ...") |
| Icona Casa | ricerca del sito | |
| Immobiliare.it, Idealista | **le loro email di avviso** | vedi sotto |

Immobiliare.it e Idealista bloccano i programmi automatici, quindi lo script
legge le email di avviso che i due portali ti mandano.

**Case vendute o in trattativa:** vengono scartate usando lo stato indicato dal
sito, il nome della foto e, come ultimo controllo, **leggendo la scritta sulla
prima foto** ("VENDUTO", "IN TRATTATIVA"...) con un OCR gratuito (RapidOCR).
La foto viene letta solo per gli annunci che hanno già superato tutti gli
altri filtri. Si disattiva con `"leggi_scritte_sulla_foto": false`.

Ogni messaggio Telegram riporta prezzo, mq, €/mq, piano e ascensore. Gli
annunci senza piano indicato vengono scartati, perché potrebbero essere piani
terra. Se manca solo l'ascensore, l'annuncio arriva con l'avviso
"⚠️ ascensore da verificare". Se la stessa casa compare su più
siti, ricevi **un solo messaggio** con tutti i link. Se un annuncio già visto
**abbassa il prezzo**, ricevi un messaggio "📉 prezzo ribassato".

**Pagina web con tutte le case:** https://rareseed11.github.io/bari-case-alert/
(GitHub Pages, cartella `docs/`), aggiornata a ogni controllo e subito dopo
ogni modifica al codice o a `config.json`. Contiene:
- **un'unica lista con tutte le case**, ordinate dal prezzo più basso; le
  case degli ultimi 3 giorni hanno l'etichetta "Nuova" e si mettono in cima
  scegliendo **"Nuove prima"** nell'ordinamento;
- **preferite e scartate**: con l'accesso Google (Firebase) la lista è
  condivisa tra le persone autorizzate, altrimenti resta sul telefono;
- **note sulle case**: chi è entrato con Google può scrivere una nota su ogni
  casa (es. "visita sabato"), visibile solo alle persone autorizzate;
- **menu a tendina per quartiere e ordinamento** (prezzo, €/mq, nuove prima);
- **segnali**: ribasso di prezzo, prezzo buono (€/mq almeno il 10% sotto
  la media del quartiere), piano o ascensore da verificare;
- **mappa** (OpenStreetMap): posizione dalle coordinate del sito o
  dall'indirizzo (salvate in `data/coordinate.json`); se manca, centro del
  quartiere (cerchio tratteggiato);
- **filtro Tutte / Nuove / In trattativa / Visite** in cima alla lista
  ("Visite" solo per chi è entrato con Google);
- **stato della visita** (da chiamare, visita fissata con giorno e ora,
  visitata) e **correzione di piano e ascensore**, condivisi nella lista;
- **in trattativa**: case che rispettano i filtri ma sono segnate "in
  trattativa" dal sito (etichetta, nome della foto o scritta sulla foto).
  Non arriva il messaggio Telegram; vengono ricontrollate ogni giorno e, se
  tornano libere, arriva il messaggio "✅ non è più in trattativa". Le case
  vendute o tolte dal sito spariscono dalla pagina. Se il sito dice "in
  trattativa" ma la foto dice "VENDUTO", vale la foto.

Su Telegram arrivano solo le case nuove e i ribassi di prezzo.

---

## Configurazione (una volta sola, circa 15 minuti)

### 1. Bot Telegram
1. Su Telegram apri **@BotFather**, scrivi `/newbot` e scegli un nome.
   Ti darà un **token** (tipo `123456:ABC-...`): conservalo.
2. Apri la chat col tuo nuovo bot e scrivigli un messaggio qualsiasi.
3. Apri nel browser `https://api.telegram.org/bot<TOKEN>/getUpdates`
   (sostituisci `<TOKEN>`) e cerca `"chat":{"id":123456789` : quel numero è il
   **chat id**.
   Per riceverli in un **gruppo** (es. con chi cerca casa con te): aggiungi il
   bot al gruppo, scrivi un messaggio nel gruppo e ripeti questo passaggio; il
   chat id del gruppo inizia con `-`.

### 2. Avvisi email di Immobiliare.it e Idealista
1. Su **immobiliare.it** e su **idealista.it** fai la ricerca con gli stessi
   filtri (Bari, i 5 quartieri, prezzo max, mq, locali, piano intermedio,
   ascensore), poi **Salva ricerca** e attiva gli avvisi email **immediati**.
2. Per Gmail crea una **password per le app**: Account Google → Sicurezza →
   Verifica in due passaggi (deve essere attiva) → *Password per le app*.
   È una password a parte, che dà accesso solo alla posta e puoi revocare
   quando vuoi. Lo script apre la casella in sola lettura.

Se preferisci non collegare la posta, togli `"email"` da `siti_attivi` in
`config.json`: gli altri sei siti funzionano lo stesso.

### 3. Repository GitHub
1. Crea un repository **privato** su GitHub (es. `bari-case-alert`) e caricaci
   questa cartella.
2. Nel repository: **Settings → Secrets and variables → Actions →
   New repository secret** e aggiungi:

   | Nome | Valore |
   |---|---|
   | `TELEGRAM_BOT_TOKEN` | il token del bot |
   | `TELEGRAM_CHAT_ID` | il chat id |
   | `EMAIL_UTENTE` | il tuo indirizzo Gmail (facoltativo) |
   | `EMAIL_PASSWORD_APP` | la password per le app (facoltativo) |

3. Vai su **Actions → Controlla annunci case → Run workflow** per il primo
   avvio. Al primo avvio ricevi **tutti** gli annunci attuali che passano i
   filtri (alcune decine di messaggi); dal secondo in poi solo i nuovi.

Da lì in poi gira da solo **ogni ora dalle 7 alle 23**, anche a PC spento.

---

## Uso quotidiano

- **Cambiare i filtri:** modifica `config.json` direttamente su GitHub (icona
  della matita) e salva. Vale dal controllo successivo.
- **Vedere cosa passerebbe i filtri oggi**, dal tuo PC:
  ```
  pip install -r requirements.txt
  python -m case_alert.main --prova
  ```
  Crea `elenco-prova.md` con la tabella degli annunci; non invia nulla.
- **Se un sito cambia struttura:** dopo 3 controlli di fila falliti ricevi un
  messaggio "⚠️ <sito> non funziona"; gli altri siti continuano a funzionare.

## Limiti da sapere

- **Gabetti:** quando la descrizione non cita il quartiere, la zona è stimata
  dalla posizione sulla mappa. Vicino ai confini (es. San Pasquale/Carrassi)
  può includere o escludere qualche annuncio per errore.
- **Carrassi** è escluso perché non era tra le zone richieste. Per includerlo
  aggiungi `"carrassi"` alla lista `zone` in `config.json` e toglilo da
  `QUARTIERI_NON_VOLUTI` in `case_alert/filtri.py`.
- **Professionecasa** raggruppa "Carrassi-Mungivacca" in un'unica zona, quindi
  da lì può arrivare anche qualche annuncio di Carrassi.
- Lo script fa poche richieste, distanziate tra loro (circa una ogni 1,5
  secondi per sito). Se un sito lo vietasse nelle sue condizioni d'uso,
  disattivalo da `siti_attivi`.
