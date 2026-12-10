# todo-planner

Todo list da riga di comando dentro un semplice file di testo, più un planner che fa il piano del giorno e
della settimana. Il file vive sul server todo-planner (un container Docker sul PC); il comando `todo` ne
tiene una copia su ogni dispositivo e funziona anche offline: le modifiche vengono unite alla prossima
sincronizzazione.

## Server (Docker, sul PC)

```sh
cp .env.example .env      # TODO_TOKEN, VAULT_DIR, token MCP, CLAUDE_CODE_OAUTH_TOKEN
docker compose up -d --build
```

Container `todo-planner` sulla porta 8095, riparte da solo (`restart: unless-stopped`). Il file dei todo e lo
stato del planner stanno nel volume `planner-data` (`/data`). Le cartelle del vault Obsidian (Carriera, Consoom,
Hobbies) sono montate in sola lettura.

API (tutte con `Authorization: Bearer <TODO_TOKEN>`):

| | |
|---|---|
| `GET /api/todo` | testo, timestamp delle righe e impronta (`etag`) |
| `PUT /api/todo` | con `If-Match: <etag>`; `409` se il file è cambiato dopo il GET |
| `GET/POST /api/todos`, `PATCH/DELETE /api/todos/{n}` | singoli todo, per la PWA e il planner |

## Planner

- **Piano di oggi** alle 7:30, **chiusura** alle 21:30, **piano della settimana** la domenica alle 18:00
  (scheduler nel container; se il PC era spento, il job parte alla riaccensione, purché sia lo stesso giorno).
- Tre fasce: `[!]` da fare (massimo 3), `[ ]` se c'è tempo, `[+]` bonus. Quello che salta non si raddoppia.
- **Cosa faccio ora?** (`todo now`): una sola cosa: la priorità, un riscaldamento breve se oggi non hai ancora
  fatto niente o hai appena rifiutato un suggerimento, uno svago dalle note la sera o a piano completato.
  Preparato in anticipo, così risponde subito.
- Fonti: la lista dei todo, la nota obiettivi (`20_Areas/Carriera/Piano d'azione dic 2026 - lug 2027.md`), le note
  di svago, Time Tracker via MCP. Sonno e allenamenti (MCP health) servono solo a calibrare il carico: non vengono
  mai mostrati. Al massimo 3 domande al giorno.
- **Stime e tempi reali:** il tempo reale si misura da «cosa faccio ora?» a [f]atto, o dall'orario del blocco
  alla spunta nel piano. La mediana del rapporto reale/stima corregge le durate dei piani (schermata week,
  `todo week`).
- Modello: Claude Code nell'immagine, con l'abbonamento. Sul PC: `claude setup-token`, poi il token in `.env`
  come `CLAUDE_CODE_OAUTH_TOKEN` e `docker compose up -d`. Senza Claude c'è un piano di riserva deterministico.

**Notifiche (Web Push):** servono HTTPS, quindi la PWA si apre tramite Tailscale: su Windows
`tailscale serve --bg 8095`, poi sul telefono (con Tailscale attivo) `https://<nome-pc>.<tailnet>.ts.net`, si aggiunge
alla schermata Home e si tocca «attiva le notifiche». Arrivano il piano del mattino, la chiusura serale e il piano
della domenica, anche fuori casa.

```sh
todo plan            # piano di oggi; --rifai ripianifica da adesso
todo now             # cosa faccio ora? [f]atto / [a]ltro / [d]opo
todo week            # obiettivi e proposta della settimana; --rifai
```

## Installazione del comando `todo`

Serve Python 3.8+, nessuna dipendenza.

**Windows** (PowerShell):
```powershell
irm https://raw.githubusercontent.com/andreadelorenzis/todo-planner/main/install.ps1 | iex
```

**Linux / macOS / Termux**:
```sh
curl -fsSL https://raw.githubusercontent.com/andreadelorenzis/todo-planner/main/install.sh | sh
```

Poi, una volta per dispositivo:
```sh
todo remote http://<PC>:8095     # default http://localhost:8095 (sul PC stesso)
todo token <TODO_TOKEN>          # il token del .env del server
```

A PC spento gli altri dispositivi lavorano offline e uniscono le modifiche alla riaccensione.
Resta disponibile la sincronizzazione via SSH con `todo remote user@host`: il file sta in `~/todo.txt` sul
server (cambiabile con `TODO_REMOTE_FILE`), che deve accettare la chiave SSH senza password.

## Uso

```sh
todo                     # apre la lista nell'editor; al salvataggio + uscita sincronizza
todo ls                  # elenco dei todo da fare (-a per includere i completati)
todo add comprare il latte
todo done 2              # anche più numeri: todo done 1 3
todo undo 2
todo edit 1 comprare latte e pane
todo rm 3
todo clear               # elimina i completati
todo sync                # forza la sincronizzazione
todo cat                 # stampa il file
todo remote URL          # cambia server: http(s)://host:8095, o user@host per SSH
todo token TOKEN         # token del server todo-planner
todo --no-sync ...       # lavora solo in locale
```

Il file è testo libero. Le righe nel formato `- [ ] cosa` / `- [x] fatto` sono i todo
(numerati da `todo ls`); titoli, note e righe vuote vengono lasciati dove sono.

Editor: `$VISUAL` o `$EDITOR`, altrimenti `nano`, `vim`, `vi` (su Windows, in mancanza, `notepad`).

## Come funziona

- File locale: `~/.todo/todo.txt` (cartella cambiabile con `TODO_HOME`); sul server: `/data/todo.txt`.
- **Ogni comando è immediato**: lavora solo sul file locale e risponde subito. La sincronizzazione
  parte in un processo in background: download del file dal server → merge a tre vie per righe con la
  copia locale (rispetto all'ultima versione sincronizzata, `~/.todo/base.txt`) → riscrittura atomica
  sul server (condizionata all'impronta). Solo `todo sync` aspetta il server e mostra l'esito.
- Al primissimo utilizzo su un dispositivo, `todo` aspetta il server una volta per scaricare la lista.
- I numeri di `done`/`undo`/`edit`/`rm` si riferiscono alla lista **mostrata l'ultima volta**: se nel
  frattempo la sync in background l'ha cambiata, il todo giusto viene ritrovato per testo (e se è stato
  cancellato altrove il comando si rifiuta invece di toccarne un altro).
- Se l'ultima sync non è riuscita, `todo ls` lo segnala; si riprova da sola al comando successivo.
- Il merge è a tre vie (stile `diff3` di git): ogni versione viene allineata con la base, quindi
  conta il contenuto delle righe e non la loro posizione. Le modifiche fatte da un solo dispositivo
  si applicano sempre. Se due dispositivi modificano **la stessa riga** mentre sono offline, vince la
  modifica **più recente** (ogni riga ha il suo timestamp, salvato in `~/.todo/meta.json` e sul server
  in `todo.txt.meta.json`). Se entrambi aggiungono todo nello stesso punto, si tengono tutti.
  Nei casi ambigui (righe spostate e modificate insieme) non si perde niente: al massimo un doppione.
- Il caricamento sul server è condizionato: se un altro dispositivo ha sincronizzato nel frattempo,
  il server rifiuta, e la sync riscarica e rifà il merge. Due sync contemporanee non si sovrascrivono.
- Se il server non è raggiungibile il comando funziona lo stesso e avvisa `offline`.

## Test

```sh
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python -m pytest -q      # i test del solo comando `todo` girano anche senza le dipendenze del server
```
