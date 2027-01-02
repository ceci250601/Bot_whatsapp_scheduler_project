# Bot WhatsApp per lo studio di riflessologia

Prima versione (v1) del bot di prenotazione appuntamenti per lo studio di riflessologia. Il progetto accompagna il passaggio dall'app WhatsApp Business standalone alla **WhatsApp Business Platform di Meta (Cloud API)** in configurazione **multi-utente**: la titolare e le collaboratrici possono continuare a rispondere dalle interfacce Meta, mentre il bot gestisce in automatico prenotazioni, spostamenti e cancellazioni.

Sono disponibili tre modalità:

- `demo`: simulatore web, nessuna credenziale;
- `twilio_sandbox`: test dal **telefono WhatsApp personale** con Twilio **Try out WhatsApp** (One Console) o con la Sandbox legacy, senza Business Portfolio Meta;
- `cloud_api`: produzione sul numero dello studio tramite Meta Cloud API.

Il repository include:

- un **backend** FastAPI con webhook Meta, webhook Twilio, motore di disponibilità e flusso conversazionale in italiano (`Europe/Rome`);
- una **demo web** a schede a tutta larghezza: chat a pagina intera, agenda mensile con creazione, modifica ed eliminazione appuntamento, slot, servizi, orari e sicurezza. Gli orari in dashboard sono sempre in formato 24 ore (`HH:MM`). Il pulsante **Guida** apre un tour in italiano: evidenzia il punto giusto, cambia scheda da solo e si può saltare. Se lo chiudi, non riparte da solo al prossimo accesso;
- **PostgreSQL** e avvio completo con Docker Compose.

## Come si inserisce nel setup multi-utente Meta

Con la Cloud API il numero dello studio non vive più solo sul telefono. I messaggi arrivano al webhook di questo backend; le risposte automatiche partono verso `graph.facebook.com`. Quando una cliente chiede **«Parla con l'operatrice»**, il bot mette in pausa quella conversazione: da quel momento la riflessologa (o un'altra utente aggiunta all'account WhatsApp Business) risponde a mano da Meta Business Suite / WhatsApp Manager. Dalla dashboard si può **riattivare il bot**.

Flusso:

1. La cliente scrive al numero dello studio.
2. Meta inoltra il messaggio a `POST /webhook`.
3. Il bot propone menu, servizi, giorni e orari liberi.
4. L'appuntamento viene salvato e lo slot non è più prenotabile da altre clienti.
5. Se serve un intervento umano, il bot si ferma su quel numero finché non viene riattivato.

## Architettura e cartelle

```
.
├── docker-compose.yml      # Avvia database, backend e demo web
├── .env.example            # Tutte le variabili d'ambiente
├── backend/                # API, webhook, motore di prenotazione
│   ├── Dockerfile
│   ├── app/
│   ├── migrations/         # Schema SQL documentato
│   └── tests/
└── demo-web/               # Demo a schede: chat, agenda mensile, servizi
    └── Dockerfile
```

| Servizio | Ruolo | Porta predefinita |
| --- | --- | --- |
| `demo-web` | Interfaccia italiana a schede per chat, agenda e servizi | [http://localhost:8080](http://localhost:8080) |
| `backend` | Webhook, API REST, logica bot | [http://localhost:8001](http://localhost:8001) |
| `db` | PostgreSQL | `localhost:5432` |

Il frontend Nginx inoltra `/api`, `/webhook`, `/webhook/twilio`, `/calendar` e `/health` al backend.

## Avvio rapido con Docker

Requisiti: Docker e Docker Compose.

```bash
cp .env.example .env
docker compose up --build
```

Poi apri [http://localhost:8080](http://localhost:8080). Per i test passo-passo della logica del bot, senza credenziali, usa la guida **Test dalla Demo Web** più sotto.

Per fermare lo stack: `docker compose down`. I dati restano nel volume `postgres_data`.

I valori predefiniti di `.env.example` servono solo alla demo locale. All'avvio il backend scrive un **WARNING** se `POSTGRES_PASSWORD`, `META_VERIFY_TOKEN` o `PRIVACY_HASH_PEPPER` sono ancora quelli di sviluppo. In produzione cambiali. Se il volume `postgres_data` esiste già, modificare `POSTGRES_PASSWORD` nel file `.env` **non** cambia la password già salvata in PostgreSQL: va aggiornata nel database, oppure va ricreato il volume solo se puoi perdere i dati.

### Servizi e orari predefiniti

All'avvio, se il database è vuoto, vengono creati:

- Riflessologia plantare, 50 minuti
- Riflessologia facciale, 40 minuti
- Prima seduta + consulenza, 60 minuti

Orari iniziali: lunedì–venerdì 09:00–13:00 e 14:30–19:00, sabato 09:00–13:00, domenica chiuso. Si possono modificare dalla demo (schede Servizi e Orari). Nella scheda **Orari** gli orari si scelgono sempre in formato 24 ore, indipendentemente dalla lingua del browser.

Nella scheda **Servizi** puoi aggiungere un trattamento, disattivarlo o riattivarlo, oppure eliminarlo in modo definitivo. Un servizio **disattivato** resta in elenco, sparisce dalle nuove prenotazioni e si può riattivare in qualsiasi momento. Un servizio **eliminato** non si può recuperare: se ci sono appuntamenti confermati futuri l'eliminazione viene rifiutata, così puoi prima annullarli o limitarti a disattivare il servizio.

Il motore calcola gli slot in base a durata del trattamento, fasce di apertura, preavviso minimo e appuntamenti già confermati. Due clienti non possono occupare lo stesso intervallo. Dalla dashboard lo studio può invece inserire un orario qualsiasi: il controllo usa sempre la durata del servizio e rifiuta le sovrapposizioni.

## Test dalla Demo Web

La demo locale su [http://localhost:8080](http://localhost:8080) permette di provare **tutta la logica del bot a 0 €**: nessuna credenziale Twilio, nessun account Meta, testo libero e pulsanti/liste cliccabili. È il modo più rapido per verificare prenotazione, spostamento, annullamento, agenda e passaggio a operatrice.

Le schede stanno in alto, a tutta larghezza: **Chat**, **Agenda studio**, **Slot liberi**, **Servizi**, **Orari**, **Sicurezza**. La scheda **Chat** mostra il simulatore WhatsApp a pagina intera, così la conversazione resta larga e facile da leggere.

### 1. Avvia i container e apri la demo

```bash
cp .env.example .env   # solo la prima volta, se `.env` non esiste ancora
docker compose up -d
```

Se le immagini non sono ancora state costruite, usa `docker compose up --build -d`. Per questi test lascia `WHATSAPP_MODE=demo` in `.env`. Poi apri [http://localhost:8080](http://localhost:8080). La prima volta compare la pagina di accesso: registrati con nome, cognome, email, password e telefono, poi entra. In alto devono comparire nome e cognome e il pulsante **Esci**. Toccando il nome si apre la scheda **Impostazioni**, dove puoi correggere nome e cognome oppure eliminare l'account. L'eliminazione chiede la password, è definitiva e non cancella appuntamenti, clienti o messaggi. In alto a destra deve comparire anche **Modalità demo**.

Gli account sono del personale dello studio: nome e cognome restano salvati sul server. Le password non vengono salvate in chiaro e non finiscono nei log. Se un account vecchio non ha ancora il nome, dopo l'accesso la pagina chiede di inserirlo.

### 2. Prova la chat come una cliente

> **Nota**: La chat nella webapp è in **demo mode** — i messaggi vengono salvati solo nel database locale, non vengono inviati realmente via Twilio/WhatsApp. I promemoria automatici invece continuano a essere inviati via Twilio se `WHATSAPP_MODE=twilio_sandbox`.



1. Apri la scheda **Chat**. Non ci sono più contatti fittizi predefiniti. Se in `.env` hai impostato `DEMO_CONTACT_NAME` e `DEMO_CONTACT_PHONE`, quel contatto compare nel menu a tendina. Altrimenti scrivi un numero (anche `+39`, con spazi o con `00`) e tocca **Apri chat**: la chat si apre per quel numero e il menu mostra nome e numero, se il nome è noto, altrimenti solo il numero.
2. Scrivi `Ciao` e invia: il bot risponde con il menu.
3. Tocca **Prenota appuntamento** e completa il flusso: servizio → giorno → orario → nome → conferma. Nel messaggio di conferma compare **Aggiungi al calendario** con un link cliccabile.
4. Tocca **I miei appuntamenti** e controlla che la prenotazione appena creata sia elencata.
5. Tocca **Sposta appuntamento**, scegli un nuovo giorno/orario e conferma.
6. Tocca **Annulla appuntamento** e conferma la disdetta.
7. Tocca **Parla con l operatrice**: il bot smette di rispondere su quella chat.
8. Per i promemoria: prenota un appuntamento per **domani** (dalla chat oppure da **Agenda studio** → **Nuovo appuntamento**). Con `REMINDERS_ENABLED=true` il messaggio parte da solo circa `REMINDER_HOURS_BEFORE` ore prima. Per inviarlo subito a un solo appuntamento, apri **Agenda studio**, tocca il giorno e usa **Invia promemoria** sulla scheda: parte anche se un promemoria è già stato inviato o se manca ancora tempo alla finestra automatica. Il pulsante globale **Invia promemoria** in alto manda invece solo quelli già in scadenza e, nella demo, anche quelli di domani. Sotto ogni appuntamento compare lo storico degli invii.

### 3. Controlla Agenda e slot liberi

1. Apri la scheda **Agenda studio**: compare il calendario del mese, con settimana che inizia di lunedì. Usa **Mese precedente**, **Mese successivo** e **Oggi** per spostarti.
2. Ogni giorno mostra gli appuntamenti con orario in formato 24 ore, servizio e cliente. Tocca un giorno per vedere il dettaglio, inviare un promemoria, modificare o eliminare una prenotazione. Sotto ogni appuntamento c'è lo storico degli invii, ad esempio `30 dic 19:01 · manuale · demo · inviato`.
3. Per inserire una prenotazione presa al telefono o in studio, tocca **Nuovo appuntamento**. Si apre un modulo con servizio, giorno (già impostato sulla data selezionata in calendario), orario di inizio libero in formato 24 ore (qualsiasi minuto, ad esempio 12:37), nome, telefono e note facoltative. Appena scegli l'orario, e ogni volta che cambi servizio o giorno, il modulo indica se quell'intervallo è libero o occupato in base alla durata del servizio, e mostra gli intervalli occupati e liberi della giornata. Il telefono può essere scritto con o senza `+39`. Al salvataggio l'appuntamento compare in agenda. Non parte un messaggio WhatsApp di conferma. Il banner dice data e ora dell'appuntamento e l'esito reale del promemoria: programmato (con giorno e ora), inviato adesso, invio non riuscito (con l'orario del nuovo tentativo, se previsto) oppure promemoria disattivati. Lo stesso banner compare dopo **Modifica**. Il pulsante **Invia promemoria** manda subito solo quelli già in scadenza: la spiegazione è nel tooltip del pulsante.
4. Con la privacy attiva (`PRIVACY_MINIMAL_DB=true`, valore predefinito) e Calendar spento, l'appuntamento compare con un codice anonimo del tipo `Cliente #XXXX` (ad esempio `Cliente #A3F9`). Il codice è ricavato dall'hash HMAC del numero WhatsApp. Se `GOOGLE_CALENDAR_ENABLED=true`, agenda e conversazioni mostrano il nome letto al volo dall'evento Calendar. Con `PRIVACY_MINIMAL_DB=false` la dashboard mostra i nomi salvati sul server.
5. Apri la scheda **Slot liberi**, scegli lo stesso servizio e lo stesso giorno: lo slot appena occupato non è più disponibile.
6. Dopo uno spostamento o un annullamento, ricontrolla Agenda e Slot liberi: l'elenco si aggiorna da solo.
7. Per provare subito i promemoria senza aspettare lo scheduler, usa il pulsante **Invia promemoria** nella stessa scheda Agenda. Il pulsante invia sia gli appuntamenti già nella finestra di anticipo sia quelli di **domani**, così puoi verificarli anche se mancano più di `REMINDER_HOURS_BEFORE` ore.

### 3a. Crea un appuntamento dalla dashboard

1. Apri [http://localhost:8080](http://localhost:8080) e vai su **Agenda studio**.
2. Tocca il giorno desiderato nel calendario, poi **Nuovo appuntamento**.
3. Scegli un servizio attivo, conferma o cambia il giorno, e inserisci un orario di inizio qualsiasi in formato 24 ore (anche 12:37, non solo gli slot del bot). Il selettore mostra ore `00–23` e minuti `00–59`, senza AM/PM.
4. Controlla il messaggio sotto l'orario: **Libero: 12:37–13:27** se la durata del servizio non incontra altri impegni, oppure **Occupato: si sovrappone a …** con cliente, fascia e servizio. Sotto trovi anche l'elenco **Occupati** e **Liberi** del giorno. Se l'orario è fuori apertura compare un avviso, ma in studio puoi comunque salvare.
5. Inserisci nome e cellulare italiano (`333…` oppure `+39 333…`). Le note sono facoltative.
6. Tocca **Salva appuntamento**. Se l'intervallo si sovrappone a un appuntamento confermato o a un impegno di Google Calendar, oppure il telefono non è valido, il modulo mostra l'errore in italiano e resta aperto.
7. Controlla il calendario del mese e il dettaglio del giorno: la nuova prenotazione è in elenco. Il banner di conferma dice per quando è salvato l'appuntamento e se il promemoria WhatsApp partirà in automatico, è stato inviato adesso, non è partito (con eventuale nuovo tentativo) oppure è disattivato. Funziona in ogni `WHATSAPP_MODE` e sia con privacy attiva sia con `PRIVACY_MINIMAL_DB=false`. Il flusso WhatsApp delle clienti continua a proporre solo gli slot della griglia.

### 3a-bis. Modifica o elimina un appuntamento dall'agenda

1. In **Agenda studio** tocca il giorno e, sulla scheda dell'appuntamento, usa **Modifica** oppure **Elimina**. Il flusso WhatsApp continua a usare l'annullamento (`POST /api/appointments/{id}/cancel`).
2. **Modifica** riapre lo stesso modulo, già compilato, con il selettore orario a 24 ore. Il controllo libero/occupato esclude l'appuntamento stesso. Se cambi giorno, orario o servizio, il backend applica il controllo sovrapposizioni, azzera `reminder_sent_at` e sostituisce il timer del promemoria; se Google Calendar è attivo aggiorna anche l'evento. Non parte un WhatsApp.
3. Con `PRIVACY_MINIMAL_DB=true` nome, telefono e note non restano in chiaro sul database. Se Calendar è attivo, una modifica di nome o telefono aggiorna l'evento; altrimenti il modulo spiega il limite. Lascia il telefono vuoto per non cambiarlo.
4. **Invia promemoria** sulla scheda manda subito il messaggio di quel solo appuntamento, anche se ne è già partito uno o se l'orario automatico non è ancora arrivato. Se il promemoria automatico non è ancora partito, il timer resta attivo e partirà comunque all'orario previsto. Non si può inviare se l'appuntamento è già passato o non esiste più. Il banner dice se l'invio è riuscito.
5. **Elimina** chiede conferma in italiano: l'operazione è definitiva. L'appuntamento viene cancellato insieme allo storico promemoria, il timer viene rimosso e, se Calendar è attivo, anche l'evento. Non parte un WhatsApp di conferma.

### 3b. Gestisci i servizi

1. Apri **Servizi** e aggiungi un trattamento con nome, nome breve, durata e descrizione.
2. **Disattiva** un servizio: resta in elenco, non è più prenotabile dal bot, e puoi **Riattivarlo**.
3. **Elimina** un servizio solo se vuoi toglierlo per sempre. La demo chiede conferma perché l'operazione è irreversibile. Se esistono appuntamenti confermati futuri, il backend risponde con un errore e il servizio resta al suo posto.

### 4. Simula una seconda cliente

Cambia cliente nella chat demo: scrivi un altro numero nel campo e tocca **Apri chat**. Da quel momento stai parlando come un'altra cliente. Le prenotazioni della prima restano in agenda; gli slot già occupati non sono prenotabili dalla seconda.

Per testare gratuitamente sul **WhatsApp reale**, con testo libero e pulsanti interattivi, passa a **Meta Cloud API** (`WHATSAPP_MODE=cloud_api`). Istruzioni nella sezione **Passare dal numero di test Meta alla Cloud API**.

## Test dal telefono con Twilio Try out WhatsApp

Questa modalità serve a provare il bot dal **tuo WhatsApp reale** senza creare un Business Portfolio Meta e senza migrare il numero dello studio. Twilio **non** supporta i pulsanti/liste native di Meta in questo ambiente di test: il bot risponde quindi con **opzioni numerate**. Rispondi con `1`, `2`, `3`…

Sulla **nuova Twilio One Console** il percorso consigliato è **Try out WhatsApp**. Il vecchio Sandbox (`+1 415 523 8886`) resta disponibile solo nella legacy Console.

### Ruoli dei due numeri durante i test WhatsApp

Durante i test ci sono sempre due ruoli distinti:

- Il **numero di prova** (il numero Twilio Trial / Try out WhatsApp, oppure il numero business di test Meta) simula il **numero WhatsApp della riflessologa**, cioè il numero collegato al bot.
- Il **tuo WhatsApp personale** simula la **cliente** che scrive per prenotare.

Dal telefono scrivi quindi *al* numero di test, come farebbe una cliente allo studio. Le risposte del bot, quando Twilio le consegna, arrivano sul tuo WhatsApp personale.

### Come funziona il flusso WhatsApp → Twilio → ngrok → Bot

All'andata il messaggio segue sempre questo percorso:

```text
WhatsApp → Twilio → ngrok → Bot
```

1. La cliente (il tuo WhatsApp personale) scrive al numero di prova.
2. Twilio riceve il messaggio e chiama il webhook HTTPS che hai configurato.
3. **ngrok** è solo il tunnel: prende la richiesta HTTP pubblica e la porta al backend locale sulla porta `8001`.
4. Il bot elabora il messaggio (menu, prenotazione, spostamento, annullamento, handover).

La cifratura in transito è già gestita da HTTPS. `TWILIO_AUTH_TOKEN` **non cifra il messaggio**. È semplicemente la **password** dell'API Twilio: insieme a `TWILIO_ACCOUNT_SID` (che fa da username) il bot la usa **al ritorno**, quando deve inviare la risposta in uscita con una chiamata REST a `api.twilio.com`.

`backend/app/api/twilio.py` ha due comportamenti:

- **Con `TWILIO_ACCOUNT_SID` e `TWILIO_AUTH_TOKEN` configurati:** il bot invia la risposta tramite una chiamata separata all'API REST di Twilio (`POST /2010-04-01/Accounts/{AccountSid}/Messages.json` su `api.twilio.com`) e risponde al webhook con `<Response></Response>` vuoto, così il messaggio non parte due volte. Questo percorso è quello previsto da **Try out WhatsApp**, che non accetta il TwiML XML diretto in risposta (`Direct TwiML XML is not supported during response`).
- **Senza `TWILIO_AUTH_TOKEN`:** il bot usa il fallback TwiML e inserisce il testo della risposta direttamente nel body HTTP: `<Response><Message>...</Message></Response>`. Quel testo è visibile in chiaro su ngrok inspect: [http://127.0.0.1:4040](http://127.0.0.1:4040).

`TWILIO_AUTH_TOKEN` abilita anche la verifica della firma `X-Twilio-Signature` sulle richieste in arrivo.

### Limite noto: Twilio One Console Trial (`Errore 21654 — ContentSid Required`)

Sugli account Trial della nuova **Twilio One Console** (`Try out WhatsApp`), Twilio blocca sia le risposte TwiML dirette sia l'invio di messaggi di testo libero (`Body`) tramite API REST. La chiamata torna `400 Bad Request` con codice **`21654` (`ContentSid Required`)**. Finché l'account non viene aggiornato, Twilio accetta solo i template Content pre-approvati di prova: il bot può ricevere i tuoi messaggi, ma la risposta libera della conversazione spesso **non arriva sul telefono**.

Il **promemoria automatico** può invece partire davvero sul WhatsApp di prova: imposta `TWILIO_REMINDER_CONTENT_SID` sul SID del template e, se serve, `TWILIO_REMINDER_CONTENT_VARIABLES`. In quel caso il backend invia `ContentSid` + `ContentVariables` e **non** usa `Body`. Istruzioni passo passo nella sezione **Test reale del promemoria con Twilio Trial**.

Trucco pratico per il debug locale, anche con questo limite:

1. In `.env` svuota temporaneamente il token: `TWILIO_AUTH_TOKEN=`
2. Riavvia il backend, ad esempio con `docker compose up -d --build` (oppure riavvia solo il servizio `backend`).
3. Invia comunque i messaggi dal tuo WhatsApp reale al numero di test.
4. Il bot esegue davvero la logica: se completi una prenotazione, l'appuntamento compare nell'agenda su [http://localhost:8080](http://localhost:8080).
5. Apri ngrok inspect su [http://127.0.0.1:4040](http://127.0.0.1:4040): nella risposta HTTP del webhook vedi il testo esatto che il bot avrebbe inviato su WhatsApp.

In questa modalità stai verificando webhook, motore di prenotazione e agenda. Per leggere le risposte sul telefono serve un account Twilio aggiornato, oppure la demo web / Meta Cloud API. Per testare tutta la logica a 0 €, con pulsanti e testo libero, usa la sezione **Test dalla Demo Web**. Per WhatsApp reale gratuito con testo libero e pulsanti interattivi passa a **Meta Cloud API** (`WHATSAPP_MODE=cloud_api`).

### 1. Crea l'account Twilio e apri Try out WhatsApp

1. Registrati su [https://www.twilio.com/try-twilio](https://www.twilio.com/try-twilio) (account trial gratuito).
2. Apri la **Twilio One Console** e vai su **Try out WhatsApp** (sezione Try it out → Communications → Send a WhatsApp message), documentazione: [https://www.twilio.com/docs/usage/trials/try-out-whatsapp](https://www.twilio.com/docs/usage/trials/try-out-whatsapp).
3. Se richiesto, accetta i termini.
4. Annota:
   - il **numero di test WhatsApp** mostrato nella console (può essere diverso da `+1 415 523 8886`, ad esempio un numero `+49…`);
   - **Account SID** e **Auth Token**.

### 2. Collega il tuo telefono

Nella pagina **Try out WhatsApp** collega il dispositivo: scansiona il QR code oppure invia dal WhatsApp personale il messaggio di join precompilato al numero di test mostrato in console. Completa l'eventuale verifica del numero.

### 3. Esponi il backend Docker su HTTPS

Twilio deve raggiungere il PC in cui gira Docker. Con lo stack già avviato (`docker compose up --build`):

**ngrok**

```bash
ngrok http 8001
```

**Cloudflare Tunnel**

```bash
cloudflared tunnel --url http://localhost:8001
```

Copia l'URL HTTPS generato, ad esempio `https://abcd1234.ngrok-free.app`.

Con ngrok puoi ispezionare le richieste in arrivo e le risposte del bot su [http://127.0.0.1:4040](http://127.0.0.1:4040). ngrok resta solo il tunnel verso la porta `8001`: non interpreta i messaggi WhatsApp e non sostituisce Twilio.

In alternativa puoi puntare il tunnel alla porta `8080` della demo web: Nginx inoltra comunque `/webhook/twilio` al backend.

### 4. Imposta il webhook su Try out WhatsApp

1. Nella pagina **Try out WhatsApp** apri la scheda **Inbound**.
2. In **Auto-Reply settings** scegli **Custom**.
3. Come webhook inserisci:

```text
https://TUO-SOTTODOMINIO/webhook/twilio
```

4. Metodo: `POST`.
5. Salva.

### 5. Attiva la modalità nel progetto

In `.env`:

```bash
WHATSAPP_MODE=twilio_sandbox
TWILIO_ACCOUNT_SID=ACxxxxxxxx
TWILIO_AUTH_TOKEN=il-tuo-auth-token
TWILIO_WHATSAPP_FROM=whatsapp:+49xxxxxxxxxx
TWILIO_WEBHOOK_URL=https://TUO-SOTTODOMINIO/webhook/twilio
```

Imposta `TWILIO_WHATSAPP_FROM` con il **numero di test mostrato nella One Console**, in formato WhatsApp (es. `whatsapp:+49...`). Il default `whatsapp:+14155238886` vale per la Sandbox legacy; se la One Console ti assegna un altro numero, usa quello come mittente delle risposte REST.

`TWILIO_ACCOUNT_SID` è lo username dell'API Twilio; `TWILIO_AUTH_TOKEN` è la password usata dal bot **al ritorno**, per inviare la risposta in uscita. Lo stesso token abilita anche la verifica della firma `X-Twilio-Signature`. `TWILIO_WEBHOOK_URL` deve coincidere **esattamente** con l'URL salvato in Twilio, altrimenti la verifica fallisce dietro tunnel o reverse proxy.

Riavvia:

```bash
docker compose up --build
```

Poi dal telefono scrivi `ciao` al numero di test. Il bot risponde con il menu numerato. Per prenotare: `1`, poi il numero del servizio, del giorno e dell'orario, quindi nome e conferma.

L'agenda su [http://localhost:8080](http://localhost:8080) mostra le stesse conversazioni e gli appuntamenti creati dal telefono. Se chiedi l'operatrice, il bot si mette in pausa; dalla dashboard puoi rispondere e poi riattivarlo. Anche i messaggi asincroni (risposta operatrice, ripresa bot) partono tramite API REST Twilio quando SID e token sono configurati.

**Try out WhatsApp** e la Sandbox sono solo per i test: per il numero definitivo dello studio usa `cloud_api`.

### Sandbox legacy (opzionale)

Se usi ancora la **legacy Console**, puoi attivare la WhatsApp Sandbox, collegare il telefono con `join <due-parole>` al numero `+1 415 523 8886` e impostare **When a message comes in** su `https://TUO-SOTTODOMINIO/webhook/twilio`. In quel caso `TWILIO_WHATSAPP_FROM` resta `whatsapp:+14155238886`. Con SID e token configurati il backend usa comunque l'invio REST, così non ci sono risposte duplicate.

## Modalità privacy-first

`PRIVACY_MINIMAL_DB=true` è il default. In questa modalità il server **non** salva numeri di telefono né nomi in chiaro su PostgreSQL e non li scrive nei log.

Cosa resta sul server:

- `phone_hash`: HMAC-SHA256 del numero normalizzato, calcolato con `PRIVACY_HASH_PEPPER`
- un codice breve per la dashboard, ad esempio `Cliente #A3F9`
- data/ora, servizio, stato e `google_event_id` dell'appuntamento
- stato minimo della conversazione (passo del flusso, scelte numerate, handover), senza testo libero con dati personali

Cosa **non** resta sul server:

- il numero WhatsApp in chiaro
- il nome della cliente in chiaro
- il testo dei messaggi che contiene nome o telefono

Il bot risponde comunque su WhatsApp usando il numero presente nella richiesta webhook corrente. Quel numero vive solo in memoria per la durata della richiesta/sessione del processo.

La demo web funziona sia con privacy attiva sia con `PRIVACY_MINIMAL_DB=false`.

- Con `PRIVACY_MINIMAL_DB=true` e Google Calendar spento, agenda e conversazioni mostrano `Cliente #XXXX`. Il codice è ricavato dai primi caratteri dell'hash HMAC del telefono (`PRIVACY_HASH_PEPPER`): serve a riconoscere la stessa cliente senza salvare nome o numero in chiaro.
- Con `PRIVACY_MINIMAL_DB=true` e `GOOGLE_CALENDAR_ENABLED=true`, la dashboard legge i nomi reali **al volo** da Google Calendar, usando `google_event_id` e una sola lettura degli eventi del periodo mostrato. Agenda studio e Conversazioni possono quindi mostrare il nome della cliente, mentre PostgreSQL continua a non contenere nomi o telefoni in chiaro.
- Se Calendar è spento, non raggiungibile, oppure manca l'evento collegato, la dashboard torna al codice `Cliente #XXXX` e resta usabile.
- Con `PRIVACY_MINIMAL_DB=false` la dashboard mostra i nomi salvati sul server, utili in debug locale.

Nella vita reale dello studio userete i nomi delle clienti. I codici `Cliente #XXXX` restano il fallback della modalità privacy-first. In produzione cambia `PRIVACY_HASH_PEPPER` con un valore lungo e casuale.

## Google Calendar della riflessologa

Di default `GOOGLE_CALENDAR_ENABLED=false`, così la demo parte senza credenziali Google. Quando è attivo:

- il calcolo degli slot esclude anche gli impegni già presenti sul calendario, compresi quelli inseriti a mano;
- alla conferma il bot crea l'evento sul calendario con nome, servizio e, se disponibile nella richiesta corrente, telefono;
- in database resta solo `google_event_id`;
- spostamento e annullamento da WhatsApp aggiornano o cancellano lo stesso evento;
- con privacy attiva, Agenda studio e Conversazioni rileggono il nome della cliente dall'evento Calendar del periodo richiesto, con una sola chiamata di intervallo e senza scrivere quel nome su PostgreSQL.

I dati identificativi reali possono quindi stare sul Google Calendar personale della riflessologa, non sul database del server. Se Calendar non risponde, la dashboard mostra di nuovo `Cliente #XXXX`.

### Configurazione passo per passo

1. Apri [Google Cloud Console](https://console.cloud.google.com/) e crea un progetto, oppure usane uno esistente.
2. Abilita **Google Calendar API**.
3. Crea un **Service Account** e genera una chiave JSON.
4. Copia l'email del Service Account, del tipo `nome@progetto.iam.gserviceaccount.com`.
5. Sul Google Calendar della riflessologa: Impostazioni → Condividi con determinate persone → aggiungi quell'email con permesso **Apportare modifiche agli eventi**.
6. Copia l'**ID calendario** (di solito l'email del calendario, oppure l'ID nelle impostazioni).
7. Salva il JSON in `secrets/google-service-account.json` (la cartella è ignorata da git).
8. In `.env`:

```bash
GOOGLE_CALENDAR_ENABLED=true
GOOGLE_CALENDAR_ID=email-o-id-del-calendario
GOOGLE_SERVICE_ACCOUNT_FILE=/run/secrets/google-service-account.json
GOOGLE_CALENDAR_ADAPTER=google
```

9. Riavvia con `docker compose up --build`.

In alternativa al file puoi mettere il JSON in `GOOGLE_SERVICE_ACCOUNT_JSON`. Non committare mai il file delle credenziali né `.env`.

Se Google Calendar non risponde, il bot non conferma la prenotazione e chiede di riprovare. I test automatici usano un adapter in memoria (`GOOGLE_CALENDAR_ADAPTER=memory`) e non chiamano Google.

## Link «Aggiungi al calendario» (promemoria gratuito)

Oltre al promemoria WhatsApp, il bot può offrire alla cliente un modo **gratuito** per salvarsi l'appuntamento nel calendario del telefono, con un avviso il giorno prima. Tutto avviene nel messaggio di conferma del bot: **non serve alcun template Meta** e non si modifica nulla sulla dashboard WhatsApp.

Quando la cliente conferma una prenotazione o uno spostamento, il bot aggiunge:

- un link **Google Calendar** (`calendar.google.com/...&action=TEMPLATE`), che apre l'evento già compilato su Android e sul web;
- se è configurato `PUBLIC_BASE_URL`, anche un file **`.ics`** servito dal backend, con un `VALARM` (default 24 ore prima). Su iPhone il file si apre in Calendario Apple; funziona anche con altri calendari.

L'annullamento **non** include questi link.

Perché è gratuito: il messaggio è una normale risposta di sessione WhatsApp, già prevista dopo che la cliente ha scritto. Non si paga un template Utility e non si usa l'API Calendar di Google per la cliente. Il link Google è solo un URL pubblico; il file `.ics` è generato dal bot.

Il contenuto dell'evento è solo nome studio, servizio, data/ora e, se impostato, `STUDIO_ADDRESS`. Non ci sono nome né telefono della cliente, anche con `PRIVACY_MINIMAL_DB=true`.

Il file `.ics` non usa l'id numerico in chiaro come unica protezione: l'URL contiene un token HMAC. Un token sbagliato, un appuntamento annullato o `CALENDAR_LINK_ENABLED=false` rispondono `404`.

### Configurazione

```bash
CALENDAR_LINK_ENABLED=true
# Demo locale, così il file .ics è raggiungibile da http://localhost:8080
PUBLIC_BASE_URL=http://localhost:8080
STUDIO_ADDRESS=Via Roma 10, Milano
CALENDAR_ALERT_HOURS_BEFORE=24
# Opzionale: se vuoto viene usato PRIVACY_HASH_PEPPER
CALENDAR_LINK_SECRET=
```

Senza `PUBLIC_BASE_URL` resta comunque il link Google. Per i test sul telefono con Twilio o Cloud API, `PUBLIC_BASE_URL` deve essere l'URL HTTPS pubblico del backend (o della demo, che inoltra `/calendar`).

Il link Google non può impostare un avviso personalizzato: il promemoria del giorno prima è nel file `.ics`. La cliente può comunque aggiungere un avviso a mano dopo aver salvato l'evento Google.

### Prova dalla demo

1. In `.env` imposta `CALENDAR_LINK_ENABLED=true` e `PUBLIC_BASE_URL=http://localhost:8080`, poi riavvia con `docker compose up --build`.
2. Dalla scheda **Chat** completa una prenotazione.
3. Nel messaggio di conferma tocca il link Google: si apre il modello evento. Tocca il link `.ics`: il browser scarica `appuntamento.ics`.
4. Sposta l'appuntamento: il nuovo messaggio di conferma contiene di nuovo i link, con il nuovo orario.
5. Annulla: il messaggio di disdetta non contiene link calendario.

### Variabili

| Variabile | Default | Significato |
| --- | --- | --- |
| `CALENDAR_LINK_ENABLED` | `true` | Aggiunge i link calendario a conferma e spostamento |
| `PUBLIC_BASE_URL` | vuoto | Base URL pubblica per il file `.ics`; se vuoto resta solo il link Google |
| `STUDIO_ADDRESS` | vuoto | Indirizzo incluso nell'evento, se valorizzato |
| `CALENDAR_ALERT_HOURS_BEFORE` | `24` | Anticipo del `VALARM` nel file `.ics` (`0` = nessun avviso) |
| `CALENDAR_LINK_SECRET` | vuoto | Segreto HMAC dei token `.ics`; se vuoto usa `PRIVACY_HASH_PEPPER` |

## Promemoria prima dell'appuntamento

Il bot può inviare da solo un promemoria WhatsApp alla cliente **prima** dell'appuntamento, con un anticipo configurabile e comunque inferiore a 24 ore. Il valore predefinito è **20 ore prima**; puoi impostare ad esempio `16` se preferisci un preavviso più corto.

Esempio di messaggio:

> Promemoria: domani giovedì 24 dicembre alle 10:00 hai il tuo appuntamento per Riflessologia plantare presso Studio di Riflessologia. Se hai bisogno di spostarlo o annullarlo, scrivi MENU.

### Come funziona

- Se `REMINDERS_ENABLED=true`, ogni appuntamento ha un timer proprio: il promemoria parte a `start_at − REMINDER_HOURS_BEFORE`, nel fuso `Europe/Rome`. Non c'è un controllo periodico.
- Il timer viene creato quando l'appuntamento nasce (chat WhatsApp, dashboard o API) e sostituito se la cliente o lo studio lo spostano. L'annullamento rimuove il timer.
- Se al momento della prenotazione l'orario di invio è già passato, ma l'appuntamento è ancora futuro e il promemoria non è partito, l'invio avviene subito.
- All'avvio il backend ricostruisce i timer dagli appuntamenti confermati futuri con `reminder_sent_at` vuoto e invia subito quelli già in scadenza. Nel log compare quanti job sono stati programmati e, per ciascuno, l'orario del trigger.
- Dopo un invio riuscito viene salvato `reminder_sent_at`, così lo stesso appuntamento non riceve due volte lo stesso promemoria. Se l'invio fallisce, il campo resta vuoto, l'errore va nei log e viene fatto un solo nuovo tentativo dopo pochi minuti.
- Se cambi `REMINDER_HOURS_BEFORE`, riavvia il backend: i timer vengono ricostruiti con il nuovo anticipo.
- `REMINDER_CHECK_INTERVAL_SECONDS` non è più usato. Se è ancora presente in `.env`, viene ignorato.
- **Invia promemoria** in alto e `POST /api/reminders/run` restano un invio manuale immediato dei soli promemoria già in scadenza.
- Sulla scheda di ogni appuntamento, **Invia promemoria** forza l'invio di quel solo messaggio, anche se è già partito o se manca ancora tempo. Se il timer automatico non è ancora scattato, resta programmato: l'invio manuale è un messaggio in più, non sostituisce quello automatico. Se l'automatico era già in scadenza o in retry e l'invio manuale riesce, il timer viene chiuso perché il promemoria è già partito.
- Ogni tentativo finisce nello storico `reminder_logs`: orario, origine (`automatico`, `manuale_singolo`, `manuale_globale`, `retry`), canale, esito e, se c'è, dettaglio errore e id del provider. Nello storico non restano telefono né nome in chiaro. Con Twilio, `inviato` vuol dire solo che Twilio ha accettato il messaggio. L'esito vero arriva dopo: `consegnato`, `letto` oppure `non consegnato`. Se c'è un URL pubblico (`TWILIO_WEBHOOK_URL` o `PUBLIC_BASE_URL`), Twilio richiama `POST /webhook/twilio/status`. Senza URL pubblico, aprendo il giorno in agenda il backend chiede a Twilio lo stato dei messaggi delle ultime 48 ore ancora in sospeso, al massimo una volta al minuto per messaggio. L'errore `63016` indica che si è fuori dalla finestra di 24 ore: la cliente deve aver scritto nelle ultime 24 ore, limite dell'account di prova. Il `63015` indica che l'iscrizione alla sandbox è scaduta o il numero non è collegato.
- In agenda, gli appuntamenti già avvisati mostrano il badge **Promemoria inviato**.

### Privacy e recapito del numero

In modalità `demo` il promemoria viene scritto nella tabella `Message` con la chiave già usata dall'appuntamento, quindi compare subito nella chat del simulatore anche con `PRIVACY_MINIMAL_DB=true` e `GOOGLE_CALENDAR_ENABLED=false`.

In `cloud_api` o `twilio_sandbox`:

- con `PRIVACY_MINIMAL_DB=false` si usa il telefono in chiaro salvato sull'appuntamento;
- con `PRIVACY_MINIMAL_DB=true` e `GOOGLE_CALENDAR_ENABLED=true` il numero viene letto **al momento dell'invio** dall'evento Google Calendar collegato (`google_event_id`). In creazione l'evento salva il telefono nella descrizione (`Telefono: …`) e nella proprietà privata `client_phone`, così il recupero è affidabile. Il numero **non** viene scritto su PostgreSQL;
- se non c'è un telefono recapitabile (privacy attiva e Calendar spento, fuori dalla demo), il bot registra un avviso nei log, salta l'invio e **non** marca `reminder_sent_at`.

### Finestra Meta di 24 ore e template Utility

Con la Cloud API i messaggi di testo libero partono solo se la cliente ha scritto nelle ultime 24 ore. Un promemoria può cadere fuori da quella finestra. In quel caso:

1. In Meta Business Manager crea un template **Utility** in italiano, ad esempio `promemoria_appuntamento`, con tre variabili nel corpo: servizio, data e ora.
2. Attendi l'approvazione di Meta.
3. Imposta `WHATSAPP_REMINDER_TEMPLATE_NAME=promemoria_appuntamento` e `WHATSAPP_REMINDER_TEMPLATE_LANG=it`.

Se il nome template è vuoto, il backend invia il testo del promemoria.

Con `WHATSAPP_MODE=twilio_sandbox`, se `TWILIO_REMINDER_CONTENT_SID` è valorizzato il promemoria parte come template Content Twilio (`ContentSid` + `ContentVariables`). Se il SID è vuoto, resta l'invio in testo libero (`Body`), utile sulla Sandbox legacy o su un account Twilio aggiornato. Sulla One Console Trial il testo libero viene rifiutato con errore `21654`.

### Prova immediata dalla demo

1. Avvia lo stack con `WHATSAPP_MODE=demo`.
2. Prenota un appuntamento per il giorno successivo: dalla chat, oppure da **Agenda studio** → **Nuovo appuntamento**.
3. Apri **Agenda studio**, seleziona la data dell'appuntamento e tocca **Invia promemoria**. Il pulsante non sostituisce lo scheduler: manda subito i promemoria già in scadenza e, nella demo, anche quelli di domani.
4. Controlla il banner con il numero di promemoria inviati, il badge **Promemoria inviato** e il messaggio nella scheda **Chat**.

Lo stesso invio immediato è disponibile con `POST /api/reminders/run`. Senza parametri usa solo la finestra `REMINDER_HOURS_BEFORE`. Con `include_tomorrow=true` include anche gli appuntamenti di domani, utile per i test. Funziona anche con `WHATSAPP_MODE=twilio_sandbox`. Con `REMINDERS_ENABLED=false` lo scheduler automatico resta spento; il pulsante e l'endpoint possono comunque inviare i promemoria in scadenza.

### Test reale del promemoria con Twilio Trial

Questa prova manda il promemoria sul **tuo WhatsApp reale** tramite Twilio Try out WhatsApp, senza aspettare 20 ore. Sulla One Console Trial serve un template Content: il testo libero non viene consegnato.

1. Completa la sezione **Test dal telefono con Twilio Try out WhatsApp** (account, join del telefono, tunnel HTTPS, webhook).
2. In `.env` imposta almeno:

```bash
WHATSAPP_MODE=twilio_sandbox
TWILIO_ACCOUNT_SID=ACxxxxxxxx
TWILIO_AUTH_TOKEN=il-tuo-auth-token
TWILIO_WHATSAPP_FROM=whatsapp:+49xxxxxxxxxx
TWILIO_WEBHOOK_URL=https://TUO-SOTTODOMINIO/webhook/twilio
REMINDERS_ENABLED=true
REMINDER_HOURS_BEFORE=20
TWILIO_REMINDER_CONTENT_SID=HXxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_REMINDER_CONTENT_VARIABLES={"1":"date","2":"time"}
```

   `TWILIO_WHATSAPP_FROM` deve essere il **numero di test mostrato nella tua console Twilio**, in formato `whatsapp:+...`. I numeri della One Console Trial sono diversi dal numero legacy `+14155238886`: se lasci il default della Sandbox, Twilio rifiuta l'invio.

3. Per recapitare il messaggio serve il telefono in chiaro. Scegli una delle due strade:
   - **prova locale semplice:** `PRIVACY_MINIMAL_DB=false` (il numero resta sull'appuntamento);
   - **privacy attiva:** `PRIVACY_MINIMAL_DB=true` e `GOOGLE_CALENDAR_ENABLED=true`, così il numero viene letto dall'evento Calendar al momento dell'invio.
4. Nella console Twilio apri il template Content che vuoi usare per il promemoria. Copia il **Content SID** (inizia di solito con `HX`) e annota le variabili del corpo, ad esempio `{{1}}` e `{{2}}`. Non serve un percorso di menu preciso: SID e variabili sono visibili nei dettagli del template. Adatta `TWILIO_REMINDER_CONTENT_VARIABLES` ai campi del template. Campi disponibili: `date` (es. `giovedì 31 dicembre`), `time` (es. `10:00`), `service`, `studio`, `datetime` (es. `giovedì 31 dicembre alle 10:00`). Il default `{"1":"date","2":"time"}` va bene se il template ha data e ora in quest'ordine.
5. Riavvia lo stack: `docker compose up --build -d`.
6. Dalla dashboard, senza curl: apri [http://localhost:8080](http://localhost:8080), vai su **Agenda studio** e tocca **Nuovo appuntamento**. Scegli servizio, giorno e un orario circa **19 ore** dopo l'ora attuale, dentro gli orari dello studio. Con anticipo di 20 ore l'appuntamento entra subito nella finestra del promemoria. Inserisci il **tuo** numero WhatsApp (con o senza `+39`) e salva. La creazione **non** invia un messaggio di conferma.
7. Attendi l'orario del timer (`inizio − REMINDER_HOURS_BEFORE`) perché parta da solo, oppure tocca subito **Invia promemoria** nella stessa scheda Agenda per mandare quelli già in scadenza.
8. Cosa aspettarsi:
   - sul telefono arriva il template Twilio, con data e ora dell'appuntamento;
   - in agenda compare il banner con il numero di promemoria inviati e il badge **Promemoria inviato**;
   - nei log del backend (`docker compose logs -f backend`) compare `Invio template Twilio ContentSid=HX...` e, in caso di errore, `Invio Twilio fallito (400):` seguito dal corpo della risposta Twilio (ad esempio `21654` / `ContentSid Required` se manca il template, oppure un errore sul mittente se `TWILIO_WHATSAPP_FROM` non è il numero della tua console).
9. Se l'invio fallisce, `reminder_sent_at` resta vuoto e il tentativo può essere ripetuto. Se il log dice che il telefono non è recapitabile, controlla `PRIVACY_MINIMAL_DB` e Calendar come al punto 3.

Le risposte conversazionali del bot (menu, conferma prenotazione) restano soggette al limite Trial sul testo libero. Questa prova verifica in modo realistico solo il **promemoria automatico**.

### Variabili

| Variabile | Default | Significato |
| --- | --- | --- |
| `REMINDERS_ENABLED` | `true` | Programma un timer per ogni appuntamento all'avvio e a ogni prenotazione |
| `REMINDER_HOURS_BEFORE` | `20` | Ore di anticipo (1–23). Puoi usare `16` o un altro valore sotto le 24 ore. Dopo una modifica riavvia il backend |
| `REMINDER_CHECK_INTERVAL_SECONDS` | `300` | Non più usato: ignorato se presente, i promemoria non fanno polling |
| `WHATSAPP_REMINDER_TEMPLATE_NAME` | vuoto | Nome del template Utility Meta; se valorizzato la Cloud API invia il template |
| `WHATSAPP_REMINDER_TEMPLATE_LANG` | `it` | Lingua del template |
| `TWILIO_REMINDER_CONTENT_SID` | vuoto | Content SID del template Twilio per il promemoria; se valorizzato in `twilio_sandbox` l'invio usa `ContentSid` |
| `TWILIO_REMINDER_CONTENT_VARIABLES` | `{"1":"date","2":"time"}` | Mappa JSON dalle variabili del template ai campi `date`, `time`, `service`, `studio`, `datetime` |

## Passare dal numero di test Meta alla Cloud API

La modalità predefinita è `WHATSAPP_MODE=demo`. Per il telefono personale senza account Meta usa la sezione Twilio Try out WhatsApp. Per collegare il numero dello studio serve un'app Meta e un URL HTTPS pubblico (Meta non accetta `localhost`).

### 1. Crea o apri l'app su Meta for Developers

1. Vai su [https://developers.facebook.com/apps](https://developers.facebook.com/apps).
2. Crea un'app di tipo business (oppure apri quella già creata) e aggiungi il prodotto **WhatsApp**.
3. In **WhatsApp → API Setup** (o **Configurazione API**) trovi:
   - un **numero di test** gratuito fornito da Meta;
   - il **Phone number ID**;
   - un **token di accesso temporaneo** (per la produzione userai un token di sistema permanente).
4. Aggiungi il tuo numero personale come destinatario di test e conferma il codice ricevuto su WhatsApp.

Finché l'app è in modalità sviluppo, il numero di test può scrivere solo ai destinatari autorizzati.

### 2. Pubblica il webhook su HTTPS

Il backend deve essere raggiungibile da Internet, ad esempio con un VPS, un tunnel (`cloudflared`, `ngrok`) o un reverse proxy TLS.

L'URL da registrare è:

```text
https://TUO-DOMINIO/webhook
```

In locale, con lo stack Docker già avviato, un tunnel verso la porta `8001` (backend) o `8080` (demo-web, che inoltra `/webhook`) va bene.

### 3. Verifica il webhook

1. In `.env` imposta un valore tuo per `META_VERIFY_TOKEN`.
2. Nella dashboard Meta: **WhatsApp → Configuration / Configurazione**.
3. Callback URL: `https://TUO-DOMINIO/webhook`
4. Verify token: lo stesso valore di `META_VERIFY_TOKEN`
5. Salva. Meta chiama `GET /webhook?hub.mode=subscribe&hub.verify_token=...&hub.challenge=...`. Se il token coincide, il backend risponde con la challenge in testo semplice.
6. Sottoscrivi il campo webhook **messages**.

Se imposti anche `META_APP_SECRET` (App Secret dell'app), il backend verifica l'header `X-Hub-Signature-256` sui `POST`.

### 4. Attiva l'invio reale

In `.env`:

```bash
WHATSAPP_MODE=cloud_api
META_ACCESS_TOKEN=il-tuo-token
META_PHONE_NUMBER_ID=id-del-numero
META_APP_SECRET=app-secret-opzionale-ma-consigliato
META_VERIFY_TOKEN=lo-stesso-token-della-dashboard
GRAPH_API_VERSION=v22.0
```

Riavvia:

```bash
docker compose up --build
```

Da questo momento i messaggi in arrivo sul numero collegato passano dal bot. La demo web resta utile per l'agenda, ma le chat reali si vedono su WhatsApp.

### 5. Produzione e multi-utente

- Sostituisci il token temporaneo con un **token di sistema** del Business Manager, con permessi `whatsapp_business_messaging` e `whatsapp_business_management`.
- Collega il numero definitivo dello studio (dopo la migrazione dalla app WhatsApp Business, quando Meta lo consente per il tuo account).
- Aggiungi le collaboratrici come utenti dell'account WhatsApp Business: potranno rispondere a mano quando il bot è in pausa.
- Tieni `META_APP_SECRET` valorizzato e servi solo HTTPS.
- I messaggi di sessione (testo, pulsanti, liste) funzionano nella finestra di 24 ore dopo l'ultimo messaggio della cliente. I promemoria automatici possono usare un template Utility approvato da Meta (`WHATSAPP_REMINDER_TEMPLATE_NAME`) per partire anche fuori da quella finestra.

## Variabili d'ambiente

| Variabile | Default | Significato |
| --- | --- | --- |
| `STUDIO_NAME` | `Studio di Riflessologia` | Nome mostrato nel bot e nella demo |
| `DEMO_CONTACT_NAME` | vuoto | Nome dell'unico contatto preselezionato nella chat demo |
| `DEMO_CONTACT_PHONE` | vuoto | Numero di quel contatto; accetta `+39`, spazi e `00` |
| `TIMEZONE` | `Europe/Rome` | Fuso usato per slot e agenda |
| `CORS_ORIGINS` | origini locali | Origini browser ammesse |
| `DATABASE_URL` | Postgres in Compose | Stringa SQLAlchemy |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `scheduler` | Credenziali del database |
| `WHATSAPP_MODE` | `demo` | `demo`, `twilio_sandbox` oppure `cloud_api` |
| `META_VERIFY_TOKEN` | `riflessologia-verify-token` | Token di verifica webhook |
| `META_ACCESS_TOKEN` | vuoto | Token Cloud API |
| `META_PHONE_NUMBER_ID` | vuoto | ID del numero WhatsApp |
| `META_APP_SECRET` | vuoto | Se presente, verifica la firma dei POST |
| `GRAPH_API_VERSION` | `v22.0` | Versione Graph API |
| `TWILIO_ACCOUNT_SID` | vuoto | Username dell'API Twilio; con il token abilita l'invio REST delle risposte |
| `TWILIO_AUTH_TOKEN` | vuoto | Password dell'API Twilio (non cifra i messaggi). Se presente verifica `X-Twilio-Signature` e, con il SID, abilita l'invio REST; se vuoto il webhook usa il fallback TwiML |
| `TWILIO_WHATSAPP_FROM` | `whatsapp:+14155238886` | Mittente WhatsApp: usa il numero di test mostrato **nella tua** console Twilio. Sulla One Console Trial è spesso un numero `+49...`, diverso dalla Sandbox legacy `+14155238886` |
| `TWILIO_WEBHOOK_URL` | vuoto | URL pubblico esatto di `/webhook/twilio` |
| `TWILIO_REMINDER_CONTENT_SID` | vuoto | Content SID del template Twilio per i promemoria (necessario sulla One Console Trial) |
| `TWILIO_REMINDER_CONTENT_VARIABLES` | `{"1":"date","2":"time"}` | Mappa JSON variabili template → `date`, `time`, `service`, `studio`, `datetime` |
| `PRIVACY_MINIMAL_DB` | `true` | Se true, niente telefoni/nomi in chiaro sul DB |
| `PRIVACY_HASH_PEPPER` | valore di sviluppo | Segreto HMAC per `phone_hash` |
| `GOOGLE_CALENDAR_ENABLED` | `false` | Attiva sync e blocchi da Google Calendar |
| `GOOGLE_CALENDAR_ID` | vuoto | ID del calendario condiviso |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | vuoto | Percorso del JSON del Service Account |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | vuoto | JSON del Service Account in variabile |
| `GOOGLE_CALENDAR_ADAPTER` | `google` | `google` oppure `memory` per i test |
| `SLOT_STEP_MINUTES` | `10` | Passo tra uno slot e il successivo |
| `BOOKING_HORIZON_DAYS` | `14` | Giorni prenotabili in avanti |
| `MIN_NOTICE_MINUTES` | `60` | Preavviso minimo |
| `CALENDAR_LINK_ENABLED` | `true` | Link «Aggiungi al calendario» dopo conferma e spostamento |
| `PUBLIC_BASE_URL` | vuoto | URL pubblico per il file `.ics` della cliente |
| `STUDIO_ADDRESS` | vuoto | Indirizzo dello studio nell'evento calendario |
| `CALENDAR_ALERT_HOURS_BEFORE` | `24` | Ore di anticipo dell'avviso nel file `.ics` |
| `CALENDAR_LINK_SECRET` | vuoto | Segreto HMAC dei token `.ics` (fallback: `PRIVACY_HASH_PEPPER`) |
| `REMINDERS_ENABLED` | `true` | Attiva i timer dei promemoria |
| `REMINDER_HOURS_BEFORE` | `20` | Ore di anticipo del promemoria (1–23; es. `16`) |
| `REMINDER_CHECK_INTERVAL_SECONDS` | `300` | Non più usato; ignorato se presente |
| `WHATSAPP_REMINDER_TEMPLATE_NAME` | vuoto | Template Utility Meta per i promemoria fuori dalla finestra 24 ore |
| `WHATSAPP_REMINDER_TEMPLATE_LANG` | `it` | Lingua del template promemoria |
| `TWILIO_REMINDER_CONTENT_SID` | vuoto | Template Content Twilio per i promemoria in modalità `twilio_sandbox` |
| `TWILIO_REMINDER_CONTENT_VARIABLES` | `{"1":"date","2":"time"}` | Mappa delle variabili del template Twilio |
| `BACKEND_PORT` | `8001` | Porta host del backend |
| `DEMO_WEB_PORT` | `8080` | Porta host della demo |
| `POSTGRES_PORT` | `5432` | Porta host di Postgres |

## Endpoint principali

### Webhook Meta

| Metodo | Percorso | Uso |
| --- | --- | --- |
| `GET` | `/webhook` | Verifica `hub.mode`, `hub.verify_token`, `hub.challenge` |
| `POST` | `/webhook` | Messaggi in arrivo (testo, pulsanti, liste) |
| `POST` | `/webhook/twilio` | Webhook Twilio Try out WhatsApp / Sandbox (`From`, `Body`, form urlencoded) |
| `POST` | `/webhook/twilio/status` | Esito di consegna Twilio (`MessageSid`, `MessageStatus`, `ErrorCode`). Firma verificata se `TWILIO_AUTH_TOKEN` è impostato |
| `GET` | `/health` | Stato del backend e modalità WhatsApp |
| `POST` | `/api/auth/register` | Crea un account dello studio (`nome`, `cognome`, `email`, `password`, `phone`) |
| `POST` | `/api/auth/login` | Accede e restituisce un token di sessione |
| `GET` | `/api/auth/me` | Nome e cognome dell'utente collegato |
| `PATCH` | `/api/auth/me` | Aggiorna nome e cognome |
| `DELETE` | `/api/auth/me` | Elimina l'account collegato. Serve la password nel corpo; se è sbagliata risponde `403`. Cancella utente e sessioni, non gli appuntamenti |
| `POST` | `/api/auth/logout` | Chiude la sessione |
| `GET` | `/calendar/{token}.ics` | File calendario della cliente (token HMAC; `404` se non valido) |

Le API della dashboard richiedono l'intestazione `Authorization: Bearer <token>`. Dopo **Esci** il token non vale più. Le pagine `index.html` e `login.html` vengono servite con `Cache-Control: no-cache`, così un aggiornamento si vede senza svuotare la cache del browser. I file in `/assets/` restano in cache a lungo.

### Demo e agenda

| Metodo | Percorso | Uso |
| --- | --- | --- |
| `GET` | `/api/settings` | Nome studio, fuso, modalità, privacy, Calendar e promemoria (`reminders_enabled`, `reminder_hours_before`) |
| `POST` | `/api/demo/inbound` | Simula un messaggio cliente |
| `POST` | `/api/demo/operator/{phone}` | Risposta manuale in handover |
| `GET` | `/api/conversations` | Elenco conversazioni |
| `GET` | `/api/conversations/{phone}/messages` | Storico chat |
| `POST` | `/api/conversations/{phone}/handover` | Pausa o riattiva il bot (`{"active": true/false}`) |
| `GET` | `/api/appointments` | Agenda (`day`, `month=AAAA-MM`, `from_day`, `to_day`, `phone`, `status`) |
| `POST` | `/api/appointments` | Crea appuntamento dalla dashboard (`phone`, `client_name`, `service_id`, `start_at`, `notes` facoltative). Accetta qualsiasi minuto; `409` se si sovrappone a un impegno esistente. La risposta include l'esito del promemoria (`reminder_status`: `scheduled`, `sent`, `failed`, `disabled`; più `reminder_scheduled_at`, `reminder_sent_at`, `reminder_retry_at`). Dalla dashboard: **Agenda studio** → **Nuovo appuntamento** |
| `PATCH` | `/api/appointments/{id}` | Modifica dalla dashboard (`phone`, `client_name`, `service_id`, `start_at`, `notes`, tutti facoltativi). Se cambiano giorno/orario/servizio riusa il controllo staff e aggiorna il timer del promemoria. Restituisce lo stesso esito promemoria della creazione. Non invia WhatsApp |
| `DELETE` | `/api/appointments/{id}` | Eliminazione definitiva dalla dashboard: rimuove riga, storico promemoria, timer e, se attivo, evento Google Calendar. Non invia WhatsApp |
| `POST` | `/api/appointments/{id}/reminder` | Invia subito il promemoria di quell'appuntamento, anche se già inviato o fuori dalla finestra `REMINDER_HOURS_BEFORE`. Rifiuta appuntamenti passati o inesistenti. Se il promemoria automatico non è ancora partito, il timer resta programmato |
| `GET` | `/api/appointments/{id}/reminders` | Storico degli invii di quell'appuntamento (senza telefono né nome in chiaro) |
| `POST` | `/api/appointments/{id}/cancel` | Annulla (flusso WhatsApp / storico; la dashboard usa **Elimina**) |
| `POST` | `/api/appointments/{id}/reschedule` | Sposta (`start_at` in query) |
| `POST` | `/api/reminders/run` | Invia i promemoria in scadenza (`include_tomorrow=true` include anche domani) |
| `GET` | `/api/slots` | Slot liberi della griglia WhatsApp (`service_id`, `day`) |
| `GET` | `/api/availability` | Occupazione del giorno e controllo di un orario libero (`service_id`, `day`, `start_at` facoltativo, `exclude_appointment_id` in modifica) |
| `GET` `POST` `PATCH` | `/api/services` | Elenco, creazione, aggiornamento e disattivazione servizi |
| `DELETE` | `/api/services/{service_id}` | Eliminazione definitiva; `409` se ci sono appuntamenti confermati futuri |
| `GET` `PUT` | `/api/working-hours` | Lettura e sostituzione orari |
| `GET` | `/api/agenda` | Riepilogo giornaliero (`day`) o mensile (`month=AAAA-MM`) |

Esempio di verifica webhook:

```bash
curl "http://localhost:8001/webhook?hub.mode=subscribe&hub.verify_token=riflessologia-verify-token&hub.challenge=12345"
```

Esempio simulatore:

```bash
curl -X POST http://localhost:8001/api/demo/inbound \
  -H "Content-Type: application/json" \
  -d '{"phone":"393331234567","text":"ciao","profile_name":"Cliente Demo"}'
```

## Test automatici

Dal backend, con le dipendenze installate:

```bash
cd backend
python -m pip install -r requirements.txt
python -m pytest -q
```

I test coprono calcolo slot, prenotazione, doppia prenotazione, spostamento, cancellazione, handover, webhook Meta, webhook Twilio (TwiML di fallback e invio REST), privacy-first, Google Calendar (inclusi i nomi letti al volo in dashboard), agenda mensile, creazione appuntamento da API/dashboard (anche a orario libero, con rifiuto delle sovrapposizioni e controllo `/api/availability`), modifica (`PATCH`) ed eliminazione definitiva (`DELETE`) dalla dashboard, invio manuale forzato del promemoria e storico invii (automatico, manuale singolo, manuale globale, retry, fallimenti e cancellazione dello storico), esito del promemoria nella risposta di creazione/modifica (`scheduled`, `sent`, `failed` con retry, `disabled`), eliminazione definitiva dei servizi, promemoria automatici con timer per appuntamento (programmazione, spostamento, annullamento, invio immediato, ricostruzione all'avvio e invio Twilio con `ContentSid`), esito di consegna Twilio (callback firmato, avanzamento dello stato, messaggio `63016` e polling di riserva) e link calendario (Google e file `.ics`).

Dal frontend:

```bash
cd demo-web
npm test
```

I test verificano il selettore orario a 24 ore, che ogni scheda della dashboard abbia una funzione di disegno presente cercandola per id e titolo, così l'aggiunta o il riordino delle schede non rompe i test, che ogni passo della Guida punti a un elemento davvero presente nella scheda indicata e che riaprendo la Guida si torni subito al primo passo.

All'avvio il backend rimuove chat e appuntamenti rimasti dai vecchi numeri fittizi della demo (`393331110001` e gli altri due preset). Gli altri appuntamenti non vengono toccati.

## Sviluppo senza Docker

Backend:

```bash
cd backend
python -m pip install -r requirements.txt
DATABASE_URL=sqlite:///./scheduler.db WHATSAPP_MODE=demo uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd demo-web
npm install
npm run dev
```

La demo di sviluppo è su [http://localhost:5173](http://localhost:5173) e inoltra le API al backend sulla porta 8000.

Nella demo, **Guida** riapre il tour anche dopo averlo saltato, sempre dal primo passo. Esc, Salta o la × lo chiudono. Il tour ricorda la chiusura nel browser, così non riparte a ogni ricarica. Tra un passo e l'altro la scheda cambia solo dopo che il contenuto è pronto, così il riquadro non compare sulla schermata precedente.

## Sicurezza, backup e CI

La scheda **Sicurezza** della dashboard è scritta per chi usa lo studio, anche dal telefono: dice in parole semplici se i dati delle clienti sono protetti, se i promemoria sono accesi, quale collegamento WhatsApp è attivo, se le password di prova vanno ancora cambiate e che il backup lo fa chi gestisce il server. I comandi tecnici restano in questa guida.

Il backend Docker gira con **un solo processo** Uvicorn. I timer dei promemoria stanno in memoria: più worker manderebbero lo stesso WhatsApp più volte. Non usare gunicorn con più worker.

Backup manuale del database, con lo stack già avviato:

```bash
docker compose --profile backup run --rm backup
```

Il file SQL viene salvato in `./backups/`. I backup più vecchi di 7 giorni vengono eliminati. Il servizio usa `PGPASSWORD` e si collega al database `db`.

Su GitHub, il workflow `.github/workflows/ci.yml` installa le dipendenze, esegue `pytest`, i test del frontend, `docker compose config` e la build delle immagini.
