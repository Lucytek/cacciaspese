<p align="center">
  <img src="docs/images/logo.png" alt="Logo di Caccia Spese" width="128">
</p>

<h1 align="center">Caccia Spese</h1>

<p align="center">Abbonamenti, bollette e spese fisse in un posto solo, con avvisi prima delle scadenze e resoconto mensile e annuale</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Lucytek/caccia-spese?style=flat-square" alt="Licenza MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/app-PWA-5A0FC8?style=flat-square&logo=pwa&logoColor=white" alt="Progressive Web App">
</p>

Tiene in un solo posto tutti i pagamenti che si ripetono (abbonamenti, bollette, rate, bollo, assicurazione auto…), avvisa prima di ogni scadenza e mostra quanto si spende al mese e in un anno.

È una web app da aggiungere alla schermata Home del telefono (PWA). Gira su un tuo server, per esempio un mini PC in casa: i dati restano lì.

## Come si presenta

<p align="center">
  <img src="docs/images/home.png" alt="Home: spese del mese, già pagate e da pagare, prossime scadenze" width="32%">
  <img src="docs/images/scadenze.png" alt="Scadenze raggruppate per mese con il totale" width="32%">
  <img src="docs/images/resoconto.png" alt="Resoconto annuale con filtri e grafico per categoria" width="32%">
</p>
<p align="center">
  <img src="docs/images/aggiungi.png" alt="Aggiunta di una nuova spesa ricorrente" width="32%">
  <img src="docs/images/avvisi.png" alt="Impostazioni degli avvisi, calendario e riepilogo del mese" width="32%">
</p>

<p align="center"><sub>Screenshot con dati di esempio.</sub></p>

## Cosa fa

- **Home**: quanto spendi questo mese, quanto hai già pagato, media mensile e costo annuo, prossime scadenze.
- **Scadenze**: tutte le scadenze dei prossimi mesi raggruppate per mese, più le spese già scadute da segnare come pagate.
- **Resoconto**: grafico dei 12 mesi per categoria, dettaglio di ogni mese e **filtri** per categoria e frequenza. Per esempio "Abbonamenti mensili" ti dice subito quanto spendi al mese solo per quelli.
- **Avvisi**: notifiche push alcuni giorni prima della scadenza, il giorno stesso e in caso di ritardo, più un riepilogo il primo del mese.
- **Import dell'estratto conto** (PDF o CSV): trova da solo le spese che si ripetono e te le propone. Legge anche i PDF protetti da password. I file non vengono mai salvati.
- **Calendario**: esporta le scadenze in un file `.ics` con promemoria.
- Le spese con addebito automatico avanzano da sole. Per le altre l'app ti chiede di segnarle come pagate.
- Funziona anche senza rete, con l'ultima copia dei dati salvata sul telefono.

## Sicurezza

- Account con password, salvata con hash scrypt, e cookie di sessione `Secure` / `SameSite=Strict`.
- Blocco temporaneo dopo 5 tentativi sbagliati.
- Senza login le API rispondono `401`, e lo script di installazione lo controlla prima di pubblicare l'app.
- Il servizio gira con limiti di memoria e CPU e con il file system in sola lettura, tranne la cartella `data/`.

## Requisiti

- Linux con systemd e Python 3.10 o più recente.
- [Tailscale](https://tailscale.com) con Funnel attivo, per avere l'HTTPS e raggiungere l'app dal telefono anche fuori casa. Le notifiche push richiedono l'HTTPS.

## Installazione

```bash
git clone https://github.com/Lucytek/caccia-spese.git ~/caccia-spese
cd ~/caccia-spese
sudo bash installa.sh
```

Lo script:
1. crea l'ambiente Python e installa le dipendenze;
2. ti fa creare il primo account;
3. installa il servizio `caccia-spese` (porta locale 8789);
4. pubblica l'app con Tailscale Funnel sulla porta 10000 e ti mostra l'indirizzo.

Poi, dal telefono: apri l'indirizzo, accedi, scegli **Aggiungi a schermata Home** e attiva le notifiche dalla scheda Avvisi.

### Gestire gli account

```bash
cd ~/caccia-spese
./venv/bin/python -m app.utenti elenco
./venv/bin/python -m app.utenti aggiungi NOME
./venv/bin/python -m app.utenti password NOME
./venv/bin/python -m app.utenti elimina NOME
```

### Impostazioni

Si cambiano nel servizio (`/etc/systemd/system/caccia-spese.service`):

| Variabile | Predefinito | Cosa fa |
|---|---|---|
| `PORT` | `8789` | porta locale del server |
| `NOTIFY_HOUR` | `9` | ora da cui partono le notifiche del giorno |
| `PUSH_CONTACT` | indirizzo dell'app | contatto inviato ai servizi push |

## Struttura

```
app/        server Python (aiohttp + SQLite)
  main.py       API, login, invio programmato delle notifiche
  scadenze.py   calcolo di scadenze, avvisi e riepiloghi
  estratto.py   lettura degli estratti conto in PDF
  auth.py       account e sessioni
  push.py       notifiche Web Push (VAPID)
  utenti.py     gestione account da terminale
static/     l'app web (index.html, service worker, icone)
docs/       logo e screenshot del README
data/       database e chiavi, creati alla prima esecuzione (non nel repository)
```

## Licenza

[MIT](LICENSE)
