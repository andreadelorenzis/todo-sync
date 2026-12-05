# todo-sync

Todo list da riga di comando dentro un semplice file di testo, sincronizzata via SSH
su un server (di default `andre@pi-node`). Funziona anche offline: le modifiche vengono
unite alla prossima connessione. Nessuna dipendenza, nessun server da installare.

## Installazione

Serve Python 3.8+ e il comando `ssh` (già presente su Windows 10+, macOS, Linux; su Termux `pkg install openssh python`).
Lo script installa il comando `todo` **e lo aggiunge al PATH** in automatico.

**Windows** (PowerShell):
```powershell
irm https://raw.githubusercontent.com/andreadelorenzis/todo-sync/main/install.ps1 | iex
```

**Linux / macOS / Termux / Raspberry Pi**:
```sh
curl -fsSL https://raw.githubusercontent.com/andreadelorenzis/todo-sync/main/install.sh | sh
```

Per aggiornare, rilancia lo stesso comando.

### Accesso al Raspberry senza password

La sincronizzazione usa SSH con chiave (niente password interattive). Su ogni dispositivo, una volta:

```sh
ssh-keygen -t ed25519            # se non hai già una chiave
ssh-copy-id andre@pi-node        # Linux/macOS/Termux
# Windows (PowerShell):
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh andre@pi-node "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

Verifica: `ssh -o BatchMode=yes andre@pi-node echo ok` deve stampare `ok`.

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
todo remote user@host    # cambia server (default andre@pi-node)
todo --no-sync ...       # lavora solo in locale
```

Il file è testo libero. Le righe nel formato `- [ ] cosa` / `- [x] fatto` sono i todo
(numerati da `todo ls`); titoli, note e righe vuote vengono lasciati dove sono.

Editor: `$VISUAL` o `$EDITOR`, altrimenti `nano`, `vim`, `vi` (su Windows, in mancanza, `notepad`).

## Come funziona

- File locale: `~/.todo/todo.txt` (cartella cambiabile con `TODO_HOME`); sul server: `~/todo.txt`
  (cambiabile con `TODO_REMOTE_FILE`).
- **Ogni comando è immediato**: lavora solo sul file locale e risponde subito. La sincronizzazione
  parte in un processo in background: `ssh cat` del file remoto → merge a tre vie per righe con la
  copia locale (rispetto all'ultima versione sincronizzata, `~/.todo/base.txt`) → riscrittura atomica
  sul server. Solo `todo sync` aspetta il server e mostra l'esito.
- Al primissimo utilizzo su un dispositivo, `todo` aspetta il server una volta per scaricare la lista.
- I numeri di `done`/`undo`/`edit`/`rm` si riferiscono alla lista **mostrata l'ultima volta**: se nel
  frattempo la sync in background l'ha cambiata, il todo giusto viene ritrovato per testo (e se è stato
  cancellato altrove il comando si rifiuta invece di toccarne un altro).
- Se l'ultima sync non è riuscita, `todo ls` lo segnala; si riprova da sola al comando successivo.
- Il merge è a tre vie (stile `diff3` di git): ogni versione viene allineata con la base, quindi
  conta il contenuto delle righe e non la loro posizione. Le modifiche fatte da un solo dispositivo
  si applicano sempre. Se due dispositivi modificano **la stessa riga** mentre sono offline, vince la
  modifica **più recente** (ogni riga ha il suo timestamp, salvato in `~/.todo/meta.json` e sul server
  in `~/todo.txt.meta.json`). Se entrambi aggiungono todo nello stesso punto, si tengono tutti.
  Nei casi ambigui (righe spostate e modificate insieme) non si perde niente: al massimo un doppione.
- Il caricamento sul server è condizionato: se un altro dispositivo ha sincronizzato nel frattempo,
  il server rifiuta, e la sync riscarica e rifà il merge. Due sync contemporanee non si sovrascrivono.
- Se il server non è raggiungibile il comando funziona lo stesso e avvisa `offline`.

## Test

```sh
python -m unittest
```
