# Progetto del front-end NeuroGirder

Bozza del 2026-12-27, scritta da girder-architect in sola lettura sul repository e da rivedere con l'utente. Le
decisioni aperte sono in fondo (§8). Agente che lo realizza: `frontend-engineer`.

## 0. Decisioni e sintesi

- Un'app sola, che usa soltanto la REST `/api/v1` e l'autenticazione di Girder (oauth2 con Keycloak). A regime la UI
  Backbone di Girder non è più raggiungibile (decisione dell'utente).
- Tecnologia: Vue 3, Vuetify 3, Vite e NiiVue 0.65 (la versione di oggi), in una cartella nuova `web/`. Non è un plugin
  Girder.
- `@girder/components` si usa solo se supera la prova del passo 0, perché non è verificato: nel repository ci sono solo
  `@girder/core` 3.2.11 e `@girder/fontello`. La libreria storica di Kitware era Vue 2 con Vuetify 2. L'architettura non
  dipende da questa libreria.
- Per costruire l'app il server non cambia.
- Le funzioni non ancora portate rimandano alla pagina della UI vecchia, sulla stessa origine e con lo stesso token.
  Così ogni tappa resta usabile.

## 1. Stato attuale

Versioni: Girder 5 al commit `203cd86` (`Dockerfile`), `@girder/core` 3.2.11, `@niivue/niivue` ^0.65, Vite 5 in
nifti_viewer e Vite 4 negli altri.

```mermaid
graph LR
  B[Browser] --> C[UI Backbone di Girder]
  C --> O[bundle oauth2]
  C --> N[bundle nifti_viewer]
  C --> H[bundle bids_hive]
  C --> I[bundle bids_import]
  H -. NiftiWidgetRegistry e review source .-> N
  I -. GET bids_hive/tools .-> H
  O & N & H & I --> A[/api/v1/]
  A --> G[Girder 5] --> M[(MongoDB, assetstore)]
  G --> W[worker per URL]
```

I bundle si agganciano alla UI con `wrap()` sulle viste del core:

- `bids_hive/.../web_client/main.js:31,152,244`;
- `bids_import/.../main.js:150,168`;
- `nifti_viewer/.../main.js:23,61`.

Test JS (`node --test`): circa 135 in nifti_viewer, 72 in bids_hive e 20 in bids_import. Nel browser non c'è nessun
test (`docs/piano-alfa.md:858`).

Problemi per il progetto, in ordine di impatto:

1. **Il viewer va riscritto.** È la voce più grande. Usano jQuery, pug e le `View` del core:
   - `LayerView.js` (1574 righe);
   - `NiftiView.js` (703);
   - `ReviewView.js` (461);
   - il widget a fette (459);
   - `SubjectPicker.js` (265);
   - `OpenImageDialog.js` (169).
2. **`@girder/components` non è verificato** (vedi il passo 0).
3. **Le regole di comparsa dei pannelli stanno solo nel client** (`bids_hive/.../main.js:152`, `views/panelMode.js`):
   sessione, soggetto, batch. Vanno riscritte fedelmente.
4. **Dopo il login OAuth il token passa nella query** (`oauth2/girder_oauth/rest.py:176`).
5. **Con un token scaduto l'utente diventa anonimo.** Sulle route pubbliche Girder risponde 200 con una risposta vuota,
   non 401 (`docs/piano-alfa.md:692`).
6. **Non c'è nessuna CSP** in `deploy/full/nginx/default.conf` né in `deploy/k8s/base/ingress.yaml`.
7. **Logica e markup Bootstrap 3 sono mescolati** in `html.js`, `cohortHtml.js`, `qcHtml.js`, `manifest.js` e
   `card.js`.

## 2. Inventario delle funzioni

### 2.1 Plugin

Il dettaglio riga per riga resta in `docs/frontend-da-portare.md`, che fa da specifica di accettazione.
`@girder/components` non copre nessuna di queste funzioni.

| Gruppo (righe di frontend-da-portare.md) | Route | Tappa |
|---|---|---|
| Scheda dataset, derivati, partecipanti, validazione, reindicizza (192-209) | `GET bids_import/dataset/:id`, `POST .../index`, `POST .../validate[/cancel]`, `GET .../validation`, `GET bids_import/datasets` | 1 |
| Upload BIDS con ripresa, controlli, pubblicazione (194-201) | `POST bids_import/staging`, `GET .../check`, `POST .../promote`, `folder`, `item`, `file`, `file/chunk`, `file/offset` | 1 |
| Pannelli e modi per livello (107-115) | `GET bids_hive/widget_settings` | 2 |
| Lancio di sessione e soggetto, form dal manifest, anteprima delle etichette, dry-run, varianti (117-133) | `GET bids_hive/tools`, `GET bids_hive/session/:id/{files,results,participant_label}`, `POST bids_hive/session/:id/{run,cancel,reset}/:tool` | 2 |
| Risultati e Logs (129, 137-146) | `GET bids_hive/folder/:id/jobs`, `GET item/:id/files`, `GET job/:id` | 2 |
| Pagina item: fette, W/L, metadati, sidecar, Parse NIfTI (89-100) | `GET item/:id`, `GET file/:id/download`, `POST item/:id/parseNifti` | 3 |
| Viewer a strati, superfici, etichette e LUT, navigazione fra soggetti, link nell'URL (12-63, 81-87) | `item`, `folder`, `file/:id/download` | 3 |
| Ricerca nei metadati NIfTI (100) | `GET resource/search?mode=nifti` | 3 |
| Batch: riepilogo, dialogo, monitor, annullamento (148-161) | `GET bids_hive/batch/targets`, `POST bids_hive/batch/run/:tool`, `GET bids_hive/batch[/:id/status]`, `POST .../cancel` | 4 |
| Coorte, filtri, export, coorti salvate, lancio (163-177) | `bids_hive/cohort`, `cohort/{datasets,export,saved}` | 4 |
| QC: insiemi, regole, rassegna, CSV, derivati (65-79) | `bids_hive/qc` e sotto-route | 5 |
| Configurazione di BIDS Hive e Workers (179-188) | `GET\|PUT bids_hive/settings`, `POST bids_hive/workers/test`, `POST bids_hive/workers/manifest/approve` | 6 |
| Login OAuth e configurazione dei provider (211-215) | `GET oauth/provider`, `PUT system/setting` | 0 e 6 |

### 2.2 Funzioni del core da sostituire

Fonte delle route: **C** se letta in `@girder/core` 3.2.11, **M** se ricordata e quindi da verificare su Swagger. La
colonna "componente atteso" è una stima a memoria, nessuna riga è verificata.

| Funzione | Route | Fonte | Componente atteso | Tappa |
|---|---|---|---|---|
| Login con password, OTP, logout, utente corrente | `GET\|DELETE user/authentication` (header `Girder-OTP`), `GET user/me` | C (`auth.js`) | sì | 0 |
| Registrazione, verifica email, reset della password | `POST user`, `user/verification`, `user/:id/verification`, `user/password/temporary` | C | in parte | 0 (registrazione), 6 |
| Profilo, cambio password, attivazione OTP | `user/:id`, `user/password`, `user/:id/otp` | C | no | 6 |
| Utenti (elenco e gestione admin) | `GET user`, `user/details`, `PUT\|DELETE user/:id` | C/M | no | 6 |
| Gruppi, membri, inviti, ruoli | `group`, `group/:id/{invitation,member,moderator,admin}` | C | no | 6 |
| Collezioni e cartelle (creare, sfogliare, modificare, cancellare; breadcrumb) | `collection`, `folder`, `item`, `file`, `*/:id/rootpath` | C | sì | 1 |
| Spostare, copiare, eliminare | `PUT resource/move`, `POST resource/copy`, `DELETE resource` | C | in parte | 1 |
| Metadati | `PUT\|DELETE {model}/:id/metadata` | C | sì | 1 |
| Permessi e condivisione | `GET\|PUT {folder,collection,group}/:id/access`, `system/access_flag` | C | sì | 1 |
| Upload generico | `POST file`, `file/chunk`, `GET file/offset`, `PUT file/:id/contents` | C (`FileModel.js:38,103,186,233`) | sì | 1 |
| Download | `GET file/:id/download`, `{item,folder}/:id/download`, `resource/download` | C/M | in parte | 1 |
| Ricerca | `GET resource/search` | C | sì | 1 |
| Job: elenco, dettaglio, log, annullamento | `GET job`, `job/all`, `job/:id`, `PUT job/:id/cancel` | M | sì | 2 |
| Chiavi API | `api_key`, `api_key/:id`, `token/scopes` | C | no | 6 |
| Assetstore e import | `assetstore`, `POST assetstore/:id/import` | C/M | no | 6 |
| Plugin (sola lettura) | `GET system/plugins` | C | no | 6 |
| Impostazioni di sistema | `GET\|PUT system/setting` | C | no | 6 |

Da non riportare senza una richiesta esplicita: import S3 dedicato, OTP gestito dall'admin, timeline, editor Markdown.

## 3. Riuso

### Moduli che si riusano senza modifiche (con i loro test)

- In `nifti_viewer/.../utils/`: `drawing.js`, `html.js`, `labels.js`, `layers.js`, `notice.js`, `orientation.js`,
  `panels.js`, `review.js`, `slices.js`, `surfaces.js`.
- `utils/render.js`. Il contorno si aggancia a un metodo interno di NiiVue 0.65 (`render.js:67-71`), quindi la versione
  di NiiVue va fissata.
- `nifti_viewer/.../constants/`.
- `bids_hive/.../views/status.js` e `views/tools/{mriqc,freesurfer,lstai}.js`. Le classi `icon-*` vanno mappate.

### Moduli che si riusano con un adattatore

`models/layerSources.js`, `models/volumeCache.js`, `views/tools/index.js` e `views/qcApi.js` dipendono solo da
`@girder/core/rest` e da `events`.

L'adattatore è di circa 40 righe, raggiunto con due alias in `web/vite.config.js`:

- **`restRequest` sopra `fetch`:**
  - stessi argomenti e dati form-encoded;
  - header `Girder-Token`;
  - un risultato con `.done` e `.fail`;
  - errori con `status` e `responseJSON`.
- **`events.on` e `events.trigger`.** `volumeCache.js:14` svuota la cache su `g:login`, e questo va conservato.

L'adattatore ha un suo test `node --test`.

### File da cui si riusano solo le funzioni di dati (il markup si riscrive)

| File | Si riusa | Si riscrive |
|---|---|---|
| `manifest.js` | `toolFromManifest`, `staticTool`, `launchParams`, `variantFormValues`, `confirmText`, `replaceText`, `formatValue`, `VARIANT_PARAM` | le funzioni `*Html` e `fieldValue($el)` |
| `paramForm.js` | solo `PER_SESSION_PARAMS` (il file importa jQuery) | form, `collectParamValues`, `applyParamValues` |
| `logsHtml.js` | `sessionOfPath`, `latestPerTool`, `logFiles`, `resultsRun`, `collectLogs` | `logsHtml` |
| `cohortHtml.js` | `NUMERIC`, `buildParams`, `exportUrl`, `parseStatus`, `parseRanges`, `launchPlan`, `formatValue`, `columnLabel` | le tabelle |
| `qcHtml.js` | `buildRule`, `parseReasons`, `parseLogins`, `firstOpenCase`, `reviewHref`, `toError`, `reasonText` | righe e tabelle |
| `upload.js` | `collectEntries`, `uploadAllowed`, `findResumable`, `alreadyThere`, `datasetName`, `preview`, `formatSize` | le funzioni `*Html` |
| `card.js` | costanti e `linkHtml` | `cardHtml` e le sezioni |

Durante la transizione i file restano dove sono e `web/` li importa con un percorso relativo. Si spostano solo quando si
cancellano i web client. Il markup vecchio non si ricicla con `v-html`.

### Codice che non si riusa

- i `main.js` dei quattro plugin;
- tutte le `View`, i template pug e i fogli stylus;
- `models/NiftiFileModel.js`;
- l'upload con `FileModel` e `FolderModel` di `UploadDialog.js`. Per l'upload a blocchi si scrive un modulo nuovo, con
  test, sulle stesse route di `FileModel.js`.

## 4. Architettura

```mermaid
graph LR
  B[Browser] -->|HTTPS| P[nginx o Ingress]
  P -->|/app/ poi /| W[nginx statico: dist di web/]
  P -->|/api/ e /static/| G[Girder 5]
  P -->|/ durante la transizione| G
  B <-->|redirect OIDC| K[Keycloak]
  G -->|code, userinfo| K
```

### Dove viene servita

L'app è contenuto statico servito da nginx davanti a Girder, sulla stessa origine. Non è un plugin che prende la radice
di Girder: così spegnere la UI vecchia è solo una modifica di instradamento, ed è reversibile.

- **Durante la transizione:** l'app sta in `/app/` e la UI vecchia in `/`.
- **A regime:** l'app sta in `/` e Girder riceve solo `/api/` e `/static/`. Che `/static/` serva davvero, per esempio
  alla pagina Swagger, è da verificare.
- **Router Vue in modalità hash con gli stessi percorsi di oggi** (`#folder/:id`, `#item/:id`, `#nifti/compare`,
  `#nifti/review`, `#bids_hive/cohort`, `#bids_hive/qc`). Così i link salvati continuano a funzionare.
- **Link nelle email di Girder:** vanno gestiti anche `#useraccount/:id/token/:token` e
  `#useraccount/:id/verification/:token` (`@girder/core/routes.js:148,161`), più gli inviti ai gruppi.
- **Dati:** un solo strato (`web/src/api/`) sopra l'adattatore. Niente Pinia finché non serve altro stato oltre
  all'utente e alla cache.

Modifiche al deploy:

| Dove | Cosa |
|---|---|
| sviluppo | server Vite in un container, con proxy di `/api` verso `girder:8080` |
| `deploy/full` | `location /app/` in `nginx/default.conf` (la riga 91 cambia allo scambio finale); `dist` in un volume o nell'immagine |
| `deploy/k8s` | immagine `web` con Deployment e Service, path in `base/ingress.yaml`, regole in `base/networkpolicy.yaml` e in `components/traefik`, `build.sh` |
| `deploy/testing` | oggi non ha nginx: va aggiunto, altrimenti l'app si prova solo in sviluppo e in full |
| `guide/` | pagine e schermate aggiornate a ogni tappa |

### Login

1. All'avvio l'app chiede `GET user/me`; se risponde null mostra la pagina di login.
2. Per Keycloak chiede `GET oauth/provider?redirect=<URL corrente>&list=true` e va all'`url` restituito. Il redirect
   deve avere lo stesso host di Girder (`oauth2/girder_oauth/rest.py:19`), quindi sulla stessa origine il plugin non si
   tocca.
3. Girder torna con `?girderToken=` e imposta il cookie (`rest.py:176,189`).
4. La prima istruzione dell'app legge il token, lo salva e lo toglie dall'URL con `history.replaceState`, come fa oggi
   `oauth2/.../web_client/main.js`.
5. Il server statico non deve registrare la query string nei log.

Il token sta nella stessa chiave del core, `localStorage.girderToken` (`auth.js:47`): durante la transizione si passa da
una UI all'altra senza rifare il login. Il cookie serve a download, export (`cohort.py:415`, `qc.py:358`), volumi
(`volumeCache.js:37`) e notifiche.

Al logout l'app chiama `DELETE user/authentication`, poi svuota la cache dei volumi e le chiavi per utente, per esempio
`diadema.batch.<root>` (`BatchPanel.js:27`).

### Notifiche dei job

- **Canale:** SSE con `new EventSource('/api/v1/notification/stream?since=…')`, autenticato dal cookie
  (`@girder/core/utilities/EventStream.js:17,100-112`). Niente websocket.
- **Scheda nascosta:** lo stream si chiude e si riapre quando la scheda torna visibile. Se `HEAD` risponde 503, le
  notifiche sono disattivate.
- **Da verificare:** i tipi di evento dei job, sullo stack di sviluppo.
- **Stato nei pannelli:** le notifiche arrivano solo a chi ha lanciato il job. Per questo lo stato resta a polling su
  `folder.diadema`, con gli intervalli di oggi, così anche i colleghi vedono i lanci degli altri.

### Errori 401 e 403

- **401:** l'app cancella il token, va al login e ricorda la route.
- **Sessione scaduta senza 401:** quando la pagina riprende il focus, l'app chiede `GET user/me`. Se risponde null
  mentre prima c'era un utente, è come un 401. Senza questo controllo le liste appaiono vuote.
- **403:** l'app mostra il `message` del server, senza fare logout.
- **400:** il `message` va accanto al modulo.
- I pulsanti nascosti (per esempio `can_launch`) sono solo una cortesia: decide il server.
- Al cambio utente si svuota tutto lo stato.

### CSP, TLS e dati dei pazienti

Le intestazioni le imposta il server statico:

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self';
object-src 'none'; frame-ancestors 'none'; base-uri 'self'
Referrer-Policy: no-referrer
X-Content-Type-Options: nosniff
```

- **Prima in prova:** la CSP va applicata prima in `Report-Only`, con viewer e upload veri. Cosa richiedano NiiVue e
  Vuetify non è verificato.
- **Ambito:** solo sulle pagine dell'app, non su Swagger né sulla UI vecchia.
- **Niente script di terze parti né CDN**, perché il token sta in `localStorage`. Font e icone vanno nel bundle.
- **TLS:** resta quello di oggi. HSTS va aggiunto solo dove il certificato è fidato.
- **Dati dei pazienti:** nessun service worker e nessuna cache persistente dei volumi. Negli URL e in `localStorage`
  solo id e preferenze, mai nomi.

## 5. Rischi

| Rischio | Contenimento |
|---|---|
| `@girder/components` non è Vue 3 o non è compatibile con Girder 5 | Passo 0 a tempo limitato. Ripiego: circa 6 componenti nostri su Vuetify (browser, breadcrumb, upload, permessi, metadati, ricerca) |
| Admin e account sono tutti da scrivere | Sono l'ultima tappa; fino ad allora restano nella UI vecchia |
| I due front-end divergono | Dopo l'uscita di una tappa, le funzioni nuove di quell'area si scrivono solo in `web/` e la UI vecchia riceve solo correzioni. `docs/frontend-da-portare.md` si spunta a ogni tappa |
| Regressioni del viewer nella riscrittura | I moduli `utils/` restano condivisi. Checklist dalle righe 18-87 di `frontend-da-portare.md` e prova su una GPU vera |
| Utenti solo OAuth, chiavi API, reset della password | Si provano entrambi i tipi di utente a ogni tappa |
| Permessi | Test con due utenti, il proprietario e uno senza accesso, nei percorsi Playwright |

Cosa si spegne e quando:

1. **Tappe 0-5:** le due UI convivono. L'app in `/app/` rimanda a `/#…` per quello che manca.
2. **Fine della tappa 5:** l'app diventa il punto d'ingresso per i ricercatori.
3. **Tappa 7:** `/` passa all'app. Per un rilascio, la UI vecchia resta raggiungibile solo con un port-forward o da
   localhost.
4. **Rilascio successivo:** si tolgono `registerPluginStaticContent` e i `web_client` dei quattro plugin, dopo aver
   spostato i moduli condivisi in `web/`. Il backend di oauth2 resta com'è.

Test:

- `node --test` per i moduli puri, l'adattatore e l'upload a blocchi. I componenti Vue non hanno bisogno di test unitari.
- Playwright: uno smoke test per tappa contro lo stack di sviluppo, con dati sintetici e un worker finto. Copre login,
  sfoglia, upload, lancio, viewer, batch ed export.
- L'ESLint di `tools/lint/` si estende a `web/`.

## 6. Piano di rilascio

Dimensioni relative: S = 1, M = 2, L = 4, XL = 8. Ogni tappa finisce con la prova del ricercatore, la revisione e
l'aggiornamento della guida. Le viste le scrive `frontend-engineer`.

| Tappa | Cosa può fare il ricercatore | Dim. | Altri agenti | Rischio principale |
|---|---|---|---|---|
| 0. Prova e base | Entrare in `/app/` con Keycloak o con la password | M | `girder-plugin-developer` (deploy) | componenti, CSP |
| 1. Dataset e sessioni | Elenco dei dataset, scheda, soggetti e sessioni, upload BIDS e generico, download, metadati, permessi | L | `girder-data-bridge` (strato dati, upload) | upload con ripresa |
| 2. Lancio e stato | Lanciare, annullare, seguire i job, leggere risultati e log | L | `girder-test-engineer` | regole dei pannelli, dry-run, sostituzione |
| 3. Viewer | Pagina item, viewer completo, superfici, etichette, ricerca NIfTI | XL | `girder-test-engineer` | regressioni |
| 4. Batch e coorte | Batch, monitor, coorte, export, lancio dalla coorte | L | — | tabella paginata lato server |
| 5. QC | Insiemi, rassegna, CSV, derivati | L | `girder-test-engineer` (cecità dei valutatori) | permessi |
| 6. Admin e account | Utenti, gruppi, chiavi API, profilo, assetstore, impostazioni, OAuth, Workers | L | `girder-plugin-developer` | secret dei worker e client secret mostrati nel browser |
| 7. Spegnimento | Un solo front-end | S | `girder-migration` (rimozione dei bundle) | link nelle email, dipendenze nascoste dalla UI vecchia |

La tappa 3 si può dividere in due: 3a con la pagina item e il viewer di base, 3b con strati avanzati, superfici ed
etichette. Nel frattempo resta il link al viewer vecchio.

### Passo 0, nel dettaglio

1. Leggere i metadati del pacchetto: `npm view @girder/components versions peerDependencies time`.
2. Se supporta Vue 3, fare una pagina di prova con login, browser e upload contro lo stack di sviluppo. Criteri:
   - funziona con Girder 5;
   - gestisce il token scaduto;
   - non lascia il token nell'URL (`docs/piano-alfa.md:692` segnala questi difetti in `trame-gwc`);
   - rispetta la CSP.
3. Scrivere qui l'esito e decidere.
4. Creare lo scheletro di `web/`, l'adattatore, il login e il deploy in `/app/`.

Stato al 2026-12-27: tappe 1, 2 e 3a scritte in `web/`, provate solo con il Girder finto (mancano prova del
ricercatore, revisione, guida e prova sul server vero). Le parti rimaste fuori sono in
`docs/frontend-da-portare.md`.

Tappa 4 (batch e coorte, 2026-12-27) scritta in `web/`, provata solo con il Girder finto. Scelte: niente dialogo a due
passi, le sessioni si scelgono nella tabella del dataset (filtri, Shift, "Select all filtered") e il pannello di lancio
chiede solo pipeline e parametri; i batch stanno nella scheda "Batches" del dataset e sotto la coorte; il batch seguito
sta nell'URL (`?batch=`) invece che in `localStorage`, e l'elenco viene dal server. Nessuna route nuova.

Tappa 6 (account e amministrazione, 2026-12-27) scritta in `web/`, provata solo con il Girder finto. Scelte: assetstore
in sola lettura; le impostazioni segrete (client secret, password SMTP) si scrivono e non si leggono; secret dei worker
e chiavi API si mostrano una volta, anche se il server oggi li restituisce in chiaro (l'app li scarta prima di metterli
nella vista, ma arrivano comunque al browser). **Da correggere sul server** prima di spegnere la UI vecchia:

| Route | Oggi | Serve |
|---|---|---|
| `GET\|PUT bids_hive/settings` (admin) | fatto (#94): prima restituiva `secret` di ogni worker | `GET` con `hasSecret`; `PUT` conserva il secret se manca; `regenerate: true` e il nuovo secret solo in quella risposta |
| `GET system/setting` (core, admin) | restituisce `oauth.*_client_secret` e `core.smtp.password` | route del core: non modificabile dai nostri plugin senza avvolgerla; da valutare |
| `GET api_key` (core) | restituisce `key` in chiaro | route del core; da valutare |
| `GET assetstore` (core, admin) | per S3 restituisce `secret` | route del core; da valutare |
| `GET user/password/temporary/:id` (core) | token di recupero nella query | route del core; non inserire la query nei log del proxy |

## 7. Vue o React

**Vue.** Porta prima a un'app completa: Vuetify ha tabelle, moduli e dialoghi già pronti, e l'eventuale libreria di
Kitware è in Vue. Con React lo strato verso Girder sarebbe tutto da scrivere. I moduli JS di oggi si riusano in entrambi
i casi.

## 8. Decisioni aperte

1. **Se `@girder/components` non passa il passo 0:** si procede con componenti nostri? Consigliato: sì.
2. **Pagina dell'item:** portare il viewer a fette così com'è, come chiede `frontend-da-portare.md`, o sostituirlo con il
   viewer a strati a un pannello? Consigliato il secondo: circa 1150 righe in meno, ma si perde la riproduzione automatica
   delle fette.
3. **`NiftiWidgetRegistry`:** `frontend-da-portare.md:101` dice di conservarla come API. In un'app unica serve ancora a
   plugin di terzi? Consigliato: no.
4. **Pagine admin:** servono tutte, o bastano utenti, gruppi, Workers e OAuth, lasciando assetstore e impostazioni a
   `bootstrap_girder.py` e a Swagger?
5. **Logout:** chiudere anche la sessione Keycloak? Richiede una modifica a oauth2, che finora non è stato toccato.
6. **Token OAuth nella query:** modificare oauth2 perché non lo passi più (basterebbe il cookie)? Stessa premessa del
   punto 5.
7. **Lingua dell'interfaccia:** resta l'inglese?

Non verificato: npm, lo stack in esecuzione e il codice server di Girder. Le route marcate M, i tipi di evento SSE e il
modo in cui il core monta la sua UI vanno controllati al passo 0. L'audit dei permessi degli endpoint non è stato rifatto.

### Risposte dell'utente (2026-12-27)

Interpretazione delle risposte date in ordine. Va confermata dove è segnato.

1. Componenti nostri se `@girder/components` non passa il passo 0: **sì** ("va bene").
2. Pagina dell'item: **si chiede al ricercatore** come preferisce vedere i metadati, cioè se basta il viewer a strati a un
   pannello o se serve la vista a fette con i metadati di oggi.
3. `NiftiWidgetRegistry`: **si toglie** (confermato dall'utente).
4. Pagine admin: **si chiede al ricercatore e al sistemista** quali servono.
5. Logout anche da Keycloak: **sì** (richiede una modifica a oauth2).
6. Token OAuth nell'URL: **configurabile** (decisione dell'utente). Oggi `oauth2/girder_oauth/rest.py:173-176` mette
   `girderToken` nella query del redirect e imposta anche il cookie. Proposta per la tappa 0: un'impostazione del
   plugin oauth2, per esempio `oauth.token_in_redirect`, predefinita a vero per la UI Backbone di oggi. A falso il
   redirect porta solo il cookie e l'app ricava il token con una chiamata autenticata dal cookie. Il metodo esatto va
   verificato sul Girder installato. È una modifica piccola a `rest.py` di oauth2, non ai provider.
   L'utente approva il token fuori dall'URL: l'app nuova lavora con l'impostazione a falso. Il valore predefinito resta
   vero finché è attiva la UI Backbone, e diventa falso allo spegnimento (tappa 7).
7. Lingua: **solo inglese** (confermato dall'utente). Niente i18n per ora.


### Parere del ricercatore e del sistemista (2026-12-27, researcher-tester, solo lettura dei documenti)

**Pagina dell'item.** Una sola vista: il viewer a strati, che si apre a un pannello sulla fetta di acquisizione, con 2x2
e 3D a un clic e con un pannello laterale dei metadati che si può chiudere. Condizioni:
- rotella per scorrere le fette, con il contatore n/N;
- slider dei volumi per i dati 4D (BOLD, DWI): conta più della riproduzione automatica, a cui si può rinunciare;
- apertura rapida (oggi 5,8 s da URL);
- una vista a fette usabile anche senza GPU (VDI). **Prima di togliere il viewer a fette va provato questo caso.**

Metadati:
- **subito, una riga per voce** (i campi assenti si mostrano come assenti):
  - matrice, numero di volumi, voxel in mm, orientamento, dtype;
  - entità BIDS;
  - TR, TE, TI, flip angle, campo;
  - per func e dwi: phase encoding, readout time, numero di b-value;
  - produttore e modello dello scanner.
- **a richiesta:** header NIfTI completo (qform e sform, affine, scl_*), sidecar con i valori ereditati, `events.tsv`,
  `bval` e `bvec`.
- **forma:** tabella filtrabile con i nomi BIDS originali e le unità, più "JSON grezzo" da copiare e scaricare.

Il confronto dei parametri fra sessioni e soggetti (righe divergenti evidenziate, export TSV) va nella coorte, come
funzione nuova dopo il porting.

**Pagine admin.**
- **Indispensabili:**
  - utenti;
  - gruppi;
  - le proprie chiavi API;
  - Workers e manifest, insieme alle altre impostazioni di BIDS Hive (utenti abilitati al lancio, modi dei pannelli);
  - job di tutti, filtrabili per stato, utente e tool, con log e Cancel.
- **Comoda:** il profilo, che diventa indispensabile se restano account locali.
- **Basta lo script:**
  - assetstore;
  - plugin, con in più una pagina "Informazioni" con le versioni;
  - impostazioni di sistema;
  - provider OAuth, che così non mostra il client secret nel browser.

Prima dello spegnimento va verificato che `bootstrap_girder.py` copra davvero assetstore, impostazioni e OAuth e che si
possa rieseguire senza danni. Swagger deve restare raggiungibile agli admin.

**Cosa farebbe preferire l'app** (le prime due sono funzioni nuove):
1. albero BIDS con lo stato per tool e tutto il percorso dall'immagine ai derivati senza cambiare pagina, con link stabili;
2. accanto a lancio ed export, il comando del tool con i parametri effettivi e lo snippet `girder_bids` equivalente;
3. errori e attese comprensibili.


## 9. Esito del passo 0 (2026-12-27)

Solo metadati (`npm view`): nessun pacchetto installato, nessuna prova nel browser.

| `@girder/components` | |
|---|---|
| Ultima versione | 4.0.2, del 2026-05-18 (4.0.0 del 2026-02-09) |
| Vue e Vuetify | Vue 3 dalla 4.x: `vue ^3.5.21` e `vuetify ^3.10.1`, come `dependencies`. La linea 3.x è Vue 2 |
| `peerDependencies` | nessuna |
| Licenza | Apache-2.0 |
| Girder 5 | né i metadati né il README la dichiarano |
| Si porta dietro | axios, moment, markdown-it, `@mdi/font`, `@fontsource/roboto`, `@vueuse/core`, qs, js-cookie, mitt, vite-svg-loader |

| Pacchetto | Ultima | Proposta in `web/package.json` | Motivo |
|---|---|---|---|
| vue | 3.5.48 (3.6 in rc) | 3.5.48 | |
| vuetify | 4.4.2 (3.x: 3.13.8) | 3.13.8 | il progetto fissa Vuetify 3 |
| vue-router | 5.7.7 (4.x: 4.6.5) | 4.6.5 | |
| vite | 8.4.6 (7.x: 7.3.8) | 7.3.8 | la 8 cambia bundler (rolldown), non provato con i moduli condivisi |
| @vitejs/plugin-vue | 6.1.2 | 6.1.2 | |
| @niivue/niivue | 0.69.0 | 0.65.0 | la versione installata in nifti_viewer; `render.js` usa un metodo interno |
| @playwright/test | 1.66.1 | 1.66.1 | |

**Raccomandazione: componenti nostri su Vuetify.** La libreria supera il requisito Vue 3, quindi non è bocciata; la
prova del passo 2 (Girder 5, token scaduto, token nell'URL, CSP) resta da fare e richiede di installarla. La
raccomandazione non la aspetta perché: l'adattatore `restRequest` serve comunque per i moduli condivisi, e la libreria
aggiungerebbe un secondo client (axios) con la sua gestione del token; impone font e icone diversi dalla direzione
visiva; le funzioni dei plugin, che sono il grosso, non le copre. Il prezzo è scrivere browser, upload, permessi,
metadati e ricerca (circa 6 componenti, tappa 1).

**Restano da verificare:**

- con `oauth.token_in_redirect` a falso l'app non ha un token: va trovato sul Girder installato un modo per ottenerlo
  dal cookie, oppure serve una route in oauth2 (autenticata dal cookie, risponde con il token). Fino ad allora l'app
  legge `girderToken` dall'URL. In quella modalità dovrà anche smettere di leggerlo: un link preparato con il token di
  un altro farebbe lavorare la vittima in quell'account (oggi succede anche con la UI Backbone);
- il logout da Keycloak richiede la modifica a oauth2 decisa sopra;
- tipi di evento SSE e route marcate M.

## 10. Direzione visiva

Pubblico: ricercatori di neuroimaging. Compito della schermata principale: dire a colpo d'occhio che cosa è stato
eseguito su quali sessioni, e che cosa richiede un intervento.

### Colori

| Nome | Hex | Uso | Contrasto su bianco / Mist |
|---|---|---|---|
| Ink | `#16212B` | testo, stato "completato" | 16,3 / 14,3 |
| Slate | `#526170` | testo secondario, "in coda", "annullato" | 6,4 / 5,6 |
| Mist | `#EDF0F3` | fondo della pagina | fondo |
| Cobalt | `#1B5BC2` | azioni, link, focus, "in esecuzione" | 6,3 / 5,5 |
| Amber | `#8A5300` | in attesa con un motivo, avvisi | 6,3 / 5,5 |
| Red | `#B0261C` | errori, azioni distruttive | 6,7 / 5,8 |

Barra laterale in Ink (testo `#C3CED9`), barra in alto e superfici bianche con bordo `#D8DEE5`. Fondo delle tabelle bianco; riquadri del viewer neri (`#000000`), come in radiologia. Solo tema chiaro per ora.

**Regola del colore:** il colore compare solo dove qualcosa si muove o richiede un intervento. "Completato", che è lo
stato normale, è Ink: niente verde. Ogni stato ha anche forma e parola, mai solo il colore.

### Caratteri

- **Atkinson Hyperlegible Next** (variabile, OFL) per tutta l'interfaccia: distingue `0/O` e `1/l/I`, che in etichette
  `sub-`, `ses-` e id contano.
- **Atkinson Hyperlegible Mono** solo dove il testo è un identificatore di file: nomi BIDS, percorsi, comandi, log.
- Scala: 13 px (tabelle e barra laterale stretta), 14 px (testo), 16 px (titoli di pannello), 18 px (nome dell'istanza),
  20 px (titoli di pagina). Cifre tabellari nelle
  colonne numeriche. Frasi con la sola iniziale maiuscola, niente maiuscoletto.

Entrambi nel bundle tramite `@fontsource-variable`. Icone: tracciati SVG di `@mdi/js`, non il font di icone.

### Layout

Direzione "console", scelta dall'utente il 2026-12-27 fra due varianti, con le correzioni del ricercatore.

- **Barra in alto** a tutta larghezza: nome o logo dell'istanza, ben visibile, e menu utente.
- **Barra laterale** in Ink: stretta (96 px, icona sopra la parola) o larga (216 px, icona accanto), stato ricordato in
  `localStorage` (`ng.side`). Le voci di amministrazione stanno nel gruppo "Admin". Sotto i 600 px diventa un menu.
- **Contenuto** su Mist; tabelle e pannelli bianchi con bordo sottile, senza ombre (l'ombra resta solo sulla card del
  login). Intestazioni di colonna in Ink 700.
- **Tabelle:** righe di 40 px; il testo lungo si tronca e resta intero nel `title`. Sotto i 960 px le colonne
  secondarie diventano una seconda riga sotto il nome.
- **Moduli:** etichette sempre visibili sopra il campo al login.

Per l'albero BIDS resta l'impianto a due colonne (albero-tabella e pannello dei dettagli):

```
+------------------------------------------------------------------------------------------------+
| NeuroGirder   Datasets  Cohort  QC  Jobs (2 running)        [Search           ]       ada  v    |
+--------------------------------------------------------------+---------------------------------+
| ds-example  /  58 subjects, 112 sessions     [Run on batch]  | sub-01 / ses-01            [x]  |
| Filter [sub-...   ] Status [any v]                           | 6 images, 1.2 GB    [Open viewer]|
|                               MRIQC    FreeSurfer   LST-AI   |                                 |
| v sub-01                      2/2      1/2          0/2      | FreeSurfer        (o) Running   |
|     ses-01  anat func         (#) Done (o) Running  --       |   started 14:02 by ada, 41 min  |
|     ses-02  anat              (#) Done ( ) Queued   --       |   worker fs-1        [Cancel]   |
| v sub-02                      1/1      0/1          0/1      |                                 |
|     ses-01  anat dwi          (#) Done (!) Waiting  (x) Fail | MRIQC             (#) Done      |
| > sub-03                      [####..]  . . .                |   Reports, metrics, logs        |
| > sub-04                                                     |                                 |
|                                                              | LST-AI            -- Not run    |
|                                                              |   [Run LST-AI]                  |
|                                                              |                                 |
|                                                              | Files                           |
|                                                              |   anat/sub-01_ses-01_T1w.nii.gz |
+--------------------------------------------------------------+---------------------------------+
  (#) Done: Ink pieno   (o) Running: Cobalt   ( ) Queued: Slate   (!) Waiting: Amber, con il motivo
  (x) Failed: Red       -- Not run
```

Sotto i 900 px il pannello dei dettagli diventa una pagina sopra l'albero e le colonne degli stati mostrano solo il
segno, con la parola nel nome accessibile.

### La cosa memorabile

**L'albero BIDS è anche la matrice degli stati.** Ogni riga porta una colonna per tool; le righe di soggetto e dataset
riassumono quelle sotto (`1/2`). Tutto il resto è sobrio.

### Principi

1. La tabella è la pagina: niente riquadri di riepilogo, numeri giganti o grafici decorativi sopra.
2. Selezionare non fa cambiare pagina: albero, dettagli, risultati e viewer restano collegati, con link stabili.
3. Ogni attesa dice il motivo; ogni errore dice cosa è successo e cosa fare, con il messaggio del server.
4. Tastiera: frecce per muoversi e aprire i rami, Invio per i dettagli, Esc per chiudere; focus Cobalt di 2 px.
5. Movimento solo in risposta a un'azione; con `prefers-reduced-motion` nessuno. "Running" è fermo, senza rotelle.
6. Il verbo è quello dell'utente e resta lo stesso: "Run MRIQC", poi "MRIQC queued".

### Rivisto contro il brief

La prima stesura era il Vuetify predefinito: menu laterale, una scheda per dataset, chip verdi, gialle e rosse, Roboto.
Andrebbe bene per qualunque gestionale. Cambiato: niente schede, perché tolgono larghezza alle colonne
dei tool (il menu laterale, escluso allora, è tornato con la variante "console", stretto); niente verde, perché con centinaia di sessioni completate il colore non direbbe più nulla; Atkinson al posto di
Roboto per le etichette ambigue; monospazio ristretto ai nomi di file.

Da verificare in tappa 1: quale route dà in blocco lo stato per tool di un dataset (candidata, già esistente:
`GET bids_hive/batch/targets`, una richiesta per tool) e se il server espone il motivo di un'attesa; se no, serve un
campo nuovo.

### Decisioni dell'utente sull'esito del passo 0 (2026-12-27)

- **Prima si prova `@girder/components`** (4.0.2) con una prova a tempo; i componenti nostri restano il ripiego.
- **Vuetify 3**, non 4.
- **Direzione visiva approvata:** solo tema chiaro, niente verde per "completed".
- Installazione: per la prova si installano solo i pacchetti necessari (vue, vuetify 3, @girder/components, vite,
  @vitejs/plugin-vue). Il resto dell'elenco (NiiVue, icone, font, Playwright) aspetta l'esito della prova.

## 11. Prova di @girder/components (2026-12-27)

**Verdetto: non adottarla. Si procede con componenti nostri su Vuetify 3** (ripiego già approvato, §8.1). Il verdetto è
parziale su login, `user/me` autenticato e upload, che non sono stati provati (nessuna sessione, il login spetta
all'utente), ma i difetti già confermati non dipendono da quelli.

La prova sta in `web/trial/`, con un suo `package.json` e lockfile: `web/package.json` non è stato toccato e lì non è
stato installato nulla.

**Installato:** vue 3.5.48, vuetify 3.13.8, @girder/components 4.0.2, vite 7.3.8, @vitejs/plugin-vue 6.1.2
(`--save-exact --ignore-scripts`). 153 voci nel lockfile (comprese le binarie di altre piattaforme), 103 pacchetti
installati, `node_modules` 161 MB (vuetify 66 MB). `npm audit --omit=dev`: 5 vulnerabilità (3 moderate, 2 alte), nella
catena `vite-svg-loader` → `svgo` → `css-select`, `css-what`, `domutils`, che la libreria dichiara fra le dipendenze di
esecuzione. `npm audit fix` non eseguito.

| Criterio | Esito | Cosa si è visto |
|---|---|---|
| 1. Girder 5: login, `user/me`, cartelle, upload | non provato | Provata solo la radice da anonimo. Dal codice, da confermare: la libreria legge il token da un cookie in JS, ma Girder 5 lo manda `HttpOnly`, quindi alla ricarica la sessione si perderebbe; per OAuth si aspetta `#girderToken=…__`, mentre il nostro oauth2 risponde con `?girderToken=`. Blocchi fissi di 64 MB, con `file/offset` per la ripresa; `GirderFileManager` non lascia cambiarli |
| 2. Token scaduto | **ko** | All'avvio con un token non valido diventa anonima senza avvisare. Una cartella rifiutata dal server appare come "No Data Available, 0-0 of 0", con l'errore solo in console (`DataBrowser.vue`, `fetchCounts`). Non ha un gestore dei 401 |
| 3. Dove sta il token | **ko** com'è, ok configurata | Di suo scrive un cookie da JS e non usa `localStorage`; senza cookie prende come token il frammento dell'URL, anche se è una route (`#folder/…`), finché `user/me` non lo azzera. Con `token`, `setLocalCookie: false` e gli eventi di login decidiamo noi. Non mette il token nell'URL |
| 4. Nostro adattatore o `localStorage.girderToken` | ok in parte | Il token si passa nelle opzioni e l'istanza axios si inietta (provati, con avviso di sessione scaduta all'avvio). Sostituire il client con `rest.js` richiede uno strato in più (`{data}`, `params`, corpo binario, avanzamento): non provato |
| 5. Stile | **ko** in parte | La palette si passa con `vuetifyConfig` (il predefinito è il tema scuro). Il carattere si cambia solo forzando con `!important`. Le icone sono il font MDI, incorporato nel CSS. Resa non controllata a occhio: le schermate del browser sono andate in timeout |
| 6. Peso (`vite build`) | **ko** | JS 803 kB (285 kB gzip), CSS 7,27 MB (3,5 MB gzip) per i font in base64 |
| 7. CSP | **ko** | Nessun `eval`. Con la CSP del §4 il font delle icone è bloccato (è un `data:`): servirebbe `font-src 'self' data:`. Vale anche per chi volesse adottarla: va aggiunto al §4 |

Altro: la libreria compila al suo interno una copia dei componenti Vuetify, e il permesso di accesso si apre solo col
tasto destro (non usabile da tastiera, dal codice).

**Per rilanciare la prova** (server fermati):

```bash
cd web/trial && npx vite                          # http://localhost:5173/  (?lib = libreria com'è)
cd web/trial && npx vite build && npx vite preview  # http://localhost:5174/  con la CSP del §4
```

Il cookie di Girder è condiviso fra le porte di `localhost`: un login o un logout dalla pagina di prova cambia anche il
cookie della UI su :8080 (download e viewer possono richiedere un nuovo accesso). A verdetto accettato, `web/trial/` si
cancella.

### Verdetto accettato (2026-12-27)

L'utente accetta il verdetto della §11: **`@girder/components` non si usa**, si procede con componenti nostri su Vuetify 3.
La cartella di prova `web/trial/` è stata cancellata.


## 12. Stato della tappa 0 (2026-12-27)

**Fatto in `web/`:** tema e font della §10 dal bundle, router in hash con le route di oggi (segnaposto con "Coming
soon"), guscio con utente e "Sign out", login con password (OTP se richiesto) e con i provider OAuth, logout,
sessione scaduta che riporta al login, elenco delle collezioni. `npm test` 12 test, lint pulito, `vite build`: JS 310 kB
(108 kB gzip), CSS 340 kB (43 kB gzip), font 90 kB. 58 pacchetti installati (`--ignore-scripts`), `npm audit
--omit=dev` 0 vulnerabilita', `node_modules` 159 MB.

**Test nel browser:** `npm run e2e` (Playwright 1.66.1, solo Chromium headless), 9 test verdi in `web/e2e/`: pagina di
login da anonimo, token dopo OAuth e token in un link, 401 e `user/me` null, elenco delle collezioni, 390 px senza
scorrimento laterale, nessuna violazione della CSP in Report-Only. Girder e' finto (`page.route`); la build e
`vite preview` le avvia Playwright, con il proxy su una porta chiusa. Trovato e corretto: a 390 px la pagina scorreva
di lato (testo per screen reader nell'intestazione della tabella) e un nome senza spazi spingeva fuori le azioni.

**Scelte aggiunte:**
- la route da riaprire sta in `sessionStorage`, non nell'URL: non finisce nel `state` OAuth ne' in Keycloak;
- `girderToken` dall'URL si accetta solo se il login OAuth e' partito dalla stessa scheda (chiude il rischio della §9);
- in sviluppo e in `vite preview` il proxy serve anche la UI classica su `/`, come in produzione;
- la CSP in Report-Only di `vite preview` non ha `frame-ancestors` (in Report-Only e' ignorata con un errore): va
  nell'header vero.

**Personalizzazione (§13):** fatta nell'app; provata con un Girder finto.

**Aggiornamento (tappa 1a):** la voce "Datasets" apre `#/datasets`, che è anche l'atterraggio predefinito; le
collezioni restano in `#/collections` con una voce propria. Stato in §14.

**Per i test:** `npm test` usa anche il Chromium di Playwright (sanitizzazione del Markdown, che vuole un DOM vero):
una volta, `npx playwright install chromium-headless-shell`.

**Manca:**
- prova con un login vero (password e Keycloak): sullo stack di sviluppo non c'e' nessun provider OAuth;
- guscio provato solo con un Girder finto, non sullo stack di sviluppo;
- deploy in `/app/` (§4) e pagina della guida.

**Server:**
- oauth2: impostazione `oauth.token_in_redirect` e, con essa a falso, `GET oauth/token` (utente loggato, autenticata
  dal cookie, risposta `{token, expires}`, `Cache-Control: no-store`). Nessuna route del core restituisce il token
  partendo dal cookie (verificato su `api/v1/token.py` e `user.py`);
- oauth2: logout anche da Keycloak.

## 13. Personalizzazione dell'istanza (2026-12-27)

Richiesta dell'utente, caso d'uso DIADEMA. Parere del ricercatore (anche da sistemista): pagina piccola, solo admin, con
anteprima e "Restore default"; dice "in quale istanza sei e con quali regole", non ridisegna l'app. Eccezione al parere
di §8 "impostazioni di sistema: basta lo script".

Dove stanno i valori, senza codice server nuovo dove possibile:
- impostazioni core, leggibili da anonimo con `GET system/public_settings`: `core.brand_name` (barra, login, titolo
  della scheda), `core.contact_email_address` (login, errori 403, job falliti), `core.privacy_notice`, `core.banner_color`
  (solo striscia o etichetta d'ambiente, mai i colori di stato);
- plugin ufficiale `girder-homepage` 5.0.27 (installato nell'immagine, `GET homepage` pubblico): `homepage.header`,
  `homepage.subheader`, `homepage.welcome_text`, `homepage.markdown` (link, protocollo, come citare), `homepage.logo`
  (file pubblico nella collezione "Homepage Assets");
- da aggiungere in `bids_hive`, una sola impostazione leggibile da anonimo: banner di manutenzione (testo, attivo, fine
  facoltativa) e collezione di atterraggio dopo il login (se l'utente non la vede, elenco).

Vincoli:
- il server non ripulisce `homepage.markdown`: l'app lo mostra solo attraverso un sanitizzatore (da scegliere con
  l'utente: `marked` + `DOMPurify` o un Markdown ridotto nostro); niente CSS, HTML o JS liberi altrove;
- non personalizzabili: palette e font, lingua ed etichette, tool visibili (pagina Workers), nomi BIDS, dei tool e dei
  parametri, nomi degli stati; "NeuroGirder" con le versioni resta in About; il nome dell'istanza non entra in percorsi,
  metadati dei derivati o API.

**Stato nell'app (2026-12-27).** Fatto in `web/`:
- nome, logo, striscia di `core.banner_color`, contatto, privacy, testi di homepage e banner di manutenzione, anche da
  anonimo (`src/branding.js`); ogni fonte può mancare senza bloccare il resto;
- sanitizzatore scelto: `marked` + `DOMPurify` con lista chiusa di tag (`src/markdown.js`), link solo `https` e
  `mailto`, niente immagini né HTML attivo;
- atterraggio dopo il login con password e al rientro da OAuth; una pagina richiesta prima del login ha la precedenza;
- pagina `/admin/customize` (solo admin) con anteprima, errori del server per campo (una richiesta per chiave
  cambiata) e "Restore default"; il logo (PNG o JPEG, fino a 200 KB) si carica, si
  sostituisce e si toglie dalla stessa pagina (`src/api/logo.js`).

Valori predefiniti (decisione dell'utente, 2026-12-27): quando il server risponde con quelli di Girder o di
girder-homepage (confronto esatto, tabella `UPSTREAM_DEFAULTS` in `web/src/branding.js`) l'app mostra "NeuroGirder" e
"BIDS neuroimaging platform", nessun testo di benvenuto, e tratta come assenti contatto e privacy di Kitware. In ogni
pagina e nell'anteprima c'è la dicitura fissa "Powered by Girder · Kitware"; "Restore default" riporta a questi valori.

**Nessun rimando alla UI classica (decisione dell'utente, 2026-12-27).** L'app non la collega più: le pagine non ancora
portate dicono "Coming soon" sulle stesse rotte hash. Il login ha "Create an account" (se `core.registration_policy` non
è `closed`) e "Forgot your password?" (entrambi solo con l'accesso a password): per ora aprono pagine segnaposto
(`/register`, `/reset-password`) che rimandano all'amministratore.

**Pagina di login (richiesta dell'utente, 2026-12-27).** Sfondo Mist con una sezione assiale (`web/src/assets/brain-axial.svg`,
circa 36 kB): contorni estratti dal template MNI152NLin2009cAsym (TemplateFlow; Fonov et al. 2011,
doi:10.1016/j.neuroimage.2010.07.033), z = 9 mm, convenzione radiologica, con lo script `web/scripts/brain-from-mni.py`.
Licenza HPND-MNI: nota di copyright nel commento del file SVG (resta nel bundle), testo completo in
`brain-axial.LICENSE.txt` e riga in About nel login. Tratto Cobalt al 10% con sfumatura radiale, statica, nascosta
sotto i 600 px; modulo su card bianca.


## 14. Tappa 1: dataset e sessioni (2026-12-27)

Parere del ricercatore (anche da sistemista), accettato dall'utente:
- pagina del dataset: testata compatta (nome, accesso, permesso dell'utente; soggetti, sessioni, datatype, dimensione,
  validazione con data, licenza; azioni Upload, Download, Cite), poi la matrice; About, Participants (aggregati),
  Derivatives, Validation, Permissions a richiesta;
- matrice e tabella sono una sola vista: riga per unità (sessione, o soggetto senza sessioni), colonne datatype con
  suffissi e conteggi e una colonna per tool (stato in sola lettura in questa tappa, totali nell'intestazione, clic che
  filtra); filtri nell'URL (etichette incollate, modalità mancante, stato), ordinamento naturale, righe virtualizzate,
  selezione multipla conservata fra i filtri, export TSV; età/sesso/gruppo spenti di default, nessun'altra colonna del TSV;
- sessione in un pannello laterale con link stabile: una riga per immagine con i sidecar sotto, parametri per modalità,
  problemi in riga (bval/volumi, IntendedFor rotto), Viewer e Download;
- upload: riquadro persistente con avanzamento, pausa e ripresa, esito per file; sessione scaduta a metà: rientro
  senza perdere l'upload; la regola di ripresa (nome e dimensione) scritta accanto alla casella;
- permessi per gruppi sull'intero dataset, ricorsivi di default; "Public" con conferma scritta.

Server: nuova route `GET bids_hive/dataset/:id/matrix` (una chiamata per tutta la matrice).
Decisione dell'utente: **il download (zip con layout BIDS, selezioni, derivati scelti) resta in sviluppo**, non entra
in questa tappa; ordine 1a matrice e pagina del dataset, 1b sessione, 1c upload, poi permessi.

**Stato della tappa 1a (2026-12-27).** Fatto in `web/`, provato solo con un Girder finto:
- `#/datasets`: `GET bids_import/datasets` con ricerca per nome e filtro raw/derivative (nell'URL);
- `#/folder/:id` (e `#/collection/:id/folder/:folderId`): testata, "Cite", matrice da
  `GET bids_hive/dataset/:id/matrix`; una cartella che non è un dataset mostra "Coming soon"; un derivativo ha la
  testata senza matrice;
- matrice: `v-data-table-virtual` con righe di 40 px, filtri nella query (`q`, `mod`, `s.<tool>`, `attention`,
  `sort`, `unit`), selezione con Shift conservata fra i filtri, export TSV nel browser (`src/matrix.js`);
- clic su una riga: pannello laterale vuoto con link stabile `?unit=<id>` (lo riempie la 1b).

Scelte: "in coda" è Slate (§10) e diventa "Waiting" Amber quando il server dà un motivo; il filtro "Queued" comprende
entrambi, come i totali del server, e "Not run" comprende i cancellati. "Needs attention" = almeno un tool fallito o in
attesa con un motivo. Con più etichette incollate il confronto è esatto e le etichette assenti sono elencate. Il filtro
sui dati è uno alla volta. Le etichette cercate stanno nel frammento dell'URL: non arrivano al server né ai suoi log,
ma restano nella cronologia del browser.

Limiti: lo stato non si aggiorna da solo (il polling arriva con la tappa 2).

**Elenco (richiesta dell'utente, 2026-12-27).** I derivati annidati in `<raw>/derivatives/` non compaiono
nell'elenco (casella "Show nested derivatives", spenta, `?nested=1`): stanno nella sezione "Derivatives" della pagina
del dataset grezzo (nome, `GeneratedBy` e versione, numero di cartelle `sub-*`, link). "Annidato" = la cartella madre si
chiama `derivatives` e sua madre è un dataset in elenco; se la madre non è leggibile il derivato resta nell'elenco.
Soggetti, sessioni, datatype, dimensione e validazione vengono dal campo `summary` di `GET bids_import/datasets`.

**Stato della tappa 1b (2026-12-27).** Pannello di sessione (`?unit=<id>`), provato solo con un Girder finto:
- file per datatype, una riga per immagine con sidecar propri ed ereditati (soggetto e radice), matrice, voxel,
  volumi e peso da `item.nifti.meta`; parametri per modalità;
- problemi in riga: sidecar mancante, header non letto, numero di valori in bval/bvec diverso dai volumi,
  `IntendedFor` verso un file che non c'è;
- si scaricano solo piccoli file di testo che l'item non ha già: `bval`, `bvec`, sidecar ereditati o non fusi
  nell'item, e il sidecar delle `fmap` (`IntendedFor` non è fra i campi salvati);
- risultati per tool: report MRIQC in un riquadro senza script (`iframe sandbox`, CSP propria), elenco dei derivati,
  log del job in sola lettura; download di un file con il link diretto e il cookie di Girder, senza token nell'URL;
- "Viewer" disabilitato fino alla tappa 3.

Limiti: un solo livello di cartelle sotto la sessione; una richiesta `item/:id/files` per item; dei derivati si
elencano i primi 50; nel report non funzionano i link verso file esterni al report.

**Server (proposta):** salvare in `nifti.meta.json_metadata` anche `IntendedFor`, o una rotta di sessione che dia
file, sidecar ereditati e lunghezze di bval/bvec in una risposta.

**Stato della tappa 1c (2026-12-27).** Upload BIDS, provato solo con un Girder finto:
- "Upload BIDS dataset" nell'elenco (destinazione: collezioni e cartelle personali con WRITE) e "Upload derivative"
  nella pagina del dataset (in `derivatives/`);
- un file alla volta a blocchi di 10 MB; pausa al blocco successivo, ripresa dal byte ricevuto (`file/offset`), esito
  per file, "Retry failed files"; il riquadro resta cambiando pagina;
- con una sessione scaduta la coda resta e riparte dopo l'accesso con password. Con OAuth la pagina si ricarica e i file
  scelti si perdono: si riseleziona la cartella e la ripresa salta i file già caricati (stesso percorso e dimensione,
  salvati dopo l'ultima modifica locale);
- controllo della struttura come avvisi, validazione facoltativa, "Publish dataset".

Limiti: la destinazione non può essere una sottocartella (manca il browser delle cartelle); niente cancellazione dello
staging dall'app.

### Prova del ricercatore sulla tappa 1 (2026-12-27)

Sullo stack di sviluppo, con il login dell'utente. Per guardare un dataset è meglio della CLI (matrice con totali, sidecar mancanti
segnalati); per lavorare mancano ancora il download e la lettura degli avvisi. Rogne da portare nelle tappe successive, in ordine:

1. Avvisi di validazione non apribili: la riga "0 errors, N warnings" deve aprire l'elenco per codice, come la UI classica.
2. Righe uguali nell'elenco dei dataset: mostrare collezione e cartella (o dataset madre per i derivati).
3. Errore del job: mostrare l'ultima riga di errore del log, senza codici ANSI, nella matrice e nel pannello.
4. Versione del tool per sessione (oggi solo nel log).
5. Filtro dei soggetti: accettare le etichette senza `sub-`.
6. Upload: elencare prima di "Publish" i file dello staging che non sono più nella cartella locale e offrire di toglierli.
7. Pagina di un derivato: link al dataset grezzo ed elenco dei file.
8. Risultati: percorso dentro `derivatives/` e download in blocco (con il download BIDS).
9. LST-AI "Cancelled" con file: dire se i file sono validi.
10. Da ricontrollare: un `?q=` diverso nella stessa scheda ha lasciato il filtro vecchio (visto una volta).

Non provati nel browser: upload vero con pausa, ripresa e pubblicazione (il selettore di cartelle non si pilota dagli strumenti;
simulato in Node), export TSV, sidecar ereditati e `IntendedFor`, report MRIQC in riquadro.

### Correzioni dopo la prova (2026-12-27)

Provate con `node --test` e Playwright su un Girder finto, non sullo stack vero.

1. Fatto: "N errors, M warnings" (elenco e pagina) apre i problemi di bids-validator per codice, con gravità, conteggio
   e messaggio (`results.codes` di `GET bids_import/dataset/:id/validation`, lo stesso campo della UI classica).
2. Fatto: sotto il nome "collezione / cartella", o "collezione / derivative of <dataset>". Si leggono una volta sola le
   cartelle madri, le collezioni e gli utenti, al massimo 6 richieste insieme.
3. Fatto: riga di errore del log senza codici ANSI nel pannello e nel suggerimento della cella fallita. Nella matrice si
   legge solo al passaggio del puntatore o col fuoco, per non fare richieste per ogni cella.
4. Fatto nel pannello (`<tool>_version` dei risultati, o `tool_version` del run). Nella matrice no: servirebbe
   `version` per cella nella risposta di `GET bids_hive/dataset/:id/matrix` (READ sulla radice, da
   `folder.diadema.<tool>.results.<tool>_version`).
5. Fatto: il soggetto si accetta con e senza `sub-`.
6. Fatto: dopo una ripresa, prima di "Publish" si elencano i file dello staging assenti dalla selezione; "Remove them
   from the upload" cancella quegli item e le cartelle rimaste vuote, solo sotto lo staging. Pubblicare resta possibile.
7. Fatto: la pagina di un derivato in `<raw>/derivatives/` ha il link al dataset grezzo; ogni derivato ha l'elenco dei
   file (sottocartelle lette all'apertura, al massimo 500 voci per cartella).
8. Fatto il percorso `derivatives/...` nei risultati; il download in blocco resta in sviluppo.
9. Fatto: un run cancellato avvisa che i file non sono risultati validati (parziali o di un run precedente).
10. Non riprodotto: un `?q=` diverso aggiorna campo e righe (matrice ed elenco); aggiunto il test.

Aggiunte del 2026-12-27 (tappa 2): "Run", "Parameters", "Cancel run", "Force reset", "Jobs"; lo stato di un job usa
gli stessi nomi di quello di una sessione.

## 15. Viewer (tappa 3, avviata il 2026-12-27)

La pagina è `#/nifti/compare`, con gli stessi link della UI di oggi (`items`, `view`, `at`, `layers`, `surfaces`,
`panels`). Si apre con "Open in viewer" dal pannello di sessione, sia sulle immagini sia sui file dei risultati.

**Si riusa per import** da `nifti_viewer/.../web_client`: `utils/layers.js`, `labels.js`, `orientation.js`,
`drawing.js` (#77), `render.js`, `surfaces.js`, `panels.js`, `notice.js`, `models/layerSources.js` e `volumeCache.js`.
I volumi si scaricano con il cookie di Girder (§4): mai il token nell'URL. In `web/src`: `views/ViewerView.vue`,
`viewerPane.js` (un NiiVue con strati e superfici), `components/Viewer{Histogram,Labels,OpenDialog,Subjects}.vue` e i
moduli puri `viewer.js`, `histogram.js`, `labelList.js`, `bidsName.js`, `surfaces.js`.

### Scelte di design (da far vedere al ricercatore)

- **Palco nero a tutta larghezza**, barra di strumenti di una riga con icone (suggerimento e tasto nel tooltip),
  colonna richiudibile con sezioni richiudibili.
- **Istogramma** dell'immagine scelta: scala logaritmica (disattivabile), due maniglie min/max trascinabili o da
  tastiera, fascia centrale per il livello, numeri di Min, Max, Window e Level modificabili; preset "Robust (2–98%)"
  (voxel non nulli), "Min–max", "FreeSurfer" sui volumi noti; asse tagliato al 99,9 percentile se la coda è lunga.
  Resta Shift+trascina sull'immagine.
- **Label**: elenco con colore, nome e numero, ricerca, mostra/nascondi, "Only" (porta il mirino sulla label), All,
  None, Only matches, export TSV; la label sotto il mirino è detta in testa ed evidenziata.
- **Open image**: elenco raggruppato (Raw data, un gruppo per pipeline), nome BIDS a pezzi (suffisso, datatype, entità) con
  il nome del file intero sotto, tipo, matrice, peso; "Replace current image", "Add as overlay", "Open side by side".
- **Terminologia**: i nomi visibili stanno in `web/src/viewerText.js`, da rivedere con il ricercatore.
- **Dopo la prova del ricercatore su dati veri** (2026-12-27): ogni vista e ogni strato dicono soggetto e sessione;
  "Open image" con i volumi utili di FreeSurfer in cima, superfici a parte e intermedi in "Other files" chiuso; colonna
  di 360 px ridimensionabile (larghezza ricordata), sezioni Layers, Surfaces, Window and level, Labels; superfici per
  coppia lh/rh con il preset "Show white + pial"; contrasto iniziale 2–98% per tutte le immagini non a etichette
  (la brainmask in sovrapposizione tiene la sua soglia).
- **Overlay sulle superfici** (`src/surfaceOverlay.js`): una scelta sola nel pannello Surfaces, per tutte le superfici
  del pannello, con il file della stessa ricostruzione ed emisfero (`label/?h.*.annot` con i colori della LUT del file,
  `surf/?h.thickness` e `?h.curv` con colormap, Min e Max). Si controllano formato e numero di vertici. Con un overlay
  il fondo è grigio e i contorni sulle fette prendono i suoi colori. La scelta non sta nel link.
- **Pagina dell'item** (`#/item/:id`): file e download, "Open in viewer", nome BIDS, header NIfTI e sidecar (stessi campi
  della scheda di sessione), link a cartella, dataset e sessione. Ci si arriva dai nomi dei file.
- **Voce "Viewer"** nel menu: senza immagini, "Choose an image…" sfoglia collezioni e cartelle
  (`components/ItemPicker.vue`, lo stesso di "Choose label table…").
- **Rassegna** (`#/nifti/review?set=&case=`): stesso viewer con il pannello `components/ReviewPanel.vue` sulle route
  `bids_hive/qc` e la logica di `utils/review.js`; tasti 1/2/3, spazio, Z, F, Ctrl+Invio come oggi. Niente altre
  immagini, soggetti, LUT, drag and drop né scrittura dell'URL. Manca l'elenco degli insiemi ("Visual QC").

| Passo | Contenuto | Stato |
|---|---|---|
| 1 | Un pannello, strati, LUT, orientamento, stato nell'URL | fatto |
| 2 | Etichette (legenda), istogramma e W/L, zoom, "Go to", scelta di un'immagine della sessione | fatto |
| 3 | Superfici FreeSurfer con colore e opacità; inflated solo in 3D | fatto |
| 4 | 1-4 pannelli con cursore e zoom collegabili, P/N fra sessioni e soggetti | fatto |
| 5 | LUT da un item, voce "Viewer" nel menu, pagina dell'item con metadati, overlay sulle superfici, rassegna QC | fatto (Girder finto) |
| 6 | Contatore delle fette, tempi su GPU vera, "Parse NIfTI" sulla pagina dell'item, apertura diretta dalla matrice | da fare |

**Limiti noti**: colori e opacità delle superfici non stanno nel link; lh e rh inflated si sovrappongono in 3D;
`MAX_LAYERS` resta 8 per pannello.

**Si lascia**: `NiftiWidgetRegistry` (deciso), il markup pug/stylus, il viewer a fette finché non è provato il caso
senza GPU.

## 16. Correzioni #95 e chiusura delle parti core (2026-12-27)

- Nessun elemento visivo nuovo: si riusano tabelle, superfici e moduli esistenti.
- Le conferme di rinomina e cancellazione stanno in un `<dialog>` nella pagina (`components/ManageActions.vue`).
- Il riepilogo di un lancio usa `confirmText` dei web client con le etichette del manifest e il flag CLI al posto delle
  chiavi (`launch.js` `planText`). La destinazione è quella del server (`plan.folder`): con i soli default
  `derivatives/<tool>` (#96), l'app non la calcola.
- La pagina QC riusa `qcApi.js` e `qcHtml.js` di bids_hive.
- Route che servirebbero (non aggiunte): dire a un non admin se può creare collezioni; contare un sottoalbero prima di
  cancellarlo; `PUT assetstore` che conservi il secret omesso.
- Elenco di ciò che manca per spegnere la UI classica: `docs/frontend-da-portare.md`, "Core di Girder".

## 17. Comandi guidati dal manifest (suite, 2026-12-27)

Obiettivo dell'utente (`docs/proposta-suite-comandi.md`): aggiungere un tool o una suite = solo manifest.

- `web/src/catalog.js` (puro): applicabilità dalle modalità presenti, ricerca (nome del comando anche parziale, poi
  titolo e suite, poi descrizione), recenti e colonne (in `localStorage` solo id di tool).
- Catalogo (`components/ToolCatalog.vue`): `<dialog>` a pagina intera, così selezione e pannello restano; dal pannello
  di sessione e dal batch si apre con "Applicable" attivo.
- File in ingresso: un campo per ruolo. Se le immagini adatte sono più di `auto` non se ne preseleziona nessuna: il
  dry-run risponde `code: ambiguous` e l'app offre la regola `selection` (`components/SelectionChoice.vue`) o la scelta
  dei file.
- `advanced` in `<details>` con il conteggio dei cambiati; default scritto sotto ogni campo.
- Il catalogo usa `outputs` e `min_version` di `GET bids_hive/tools`. Un ruolo facoltativo offre "None"
  (`<ruolo>FileId=none`) accanto ad "Automatic"; `selection` si manda solo per i tool a ruoli.

## 18. Prova sul Girder vero (2026-12-29)

- Conferma del lancio: immagini per ruolo (`selected` del dry-run), elenco delle
  sessioni che partono, motivo della destinazione quello del server (`destinationReason`), stesso lancio come
  `girder-bids run` (id e parametri cambiati, nessuna credenziale).
- "Launched by": `userId` del job, che il server ora espone agli amministratori del sito.
- MRIQC e recon-all dichiarano `advanced`. Un manifest con la stessa impronta ma contenuto diverso (`refresh` del
  Test) si aggiorna con "Update" o con "Approve all new or changed".

## Glossario dell'interfaccia

Una parola per concetto, ovunque nei testi visibili (rinomine del ricercatore approvate il 2026-12-27).

| Concetto | Si scrive | Non si scrive |
|---|---|---|
| Persona e visita | subject, session | unit, row, target |
| Modalità BIDS | datatype | |
| Voce del catalogo | tool ("Run a tool", "Choose a tool"), col nome del comando (`cli`) | |
| Elaborazioni | pipeline, col nome vero: MRIQC, FreeSurfer (recon-all), LST-AI (senza il prefisso d'istanza del titolo) | titolo del manifest |
| Stati | Not run, Queued, Waiting, Running, Completed, Failed, Cancelled (più Cancelling, in transito) | done, error |
| Prodotti | derivatives, output files | |
| Strato sopra la base | overlay | on top |
| Maschere e parcellazioni | segmentation; "labels" solo per i loro valori | |
| Viewer | view (un riquadro), "4 planes" (la disposizione), sidebar (la colonna) | panel, "4 views" |
| Validatore | BIDS Validator | validation, validate |
| Fine di un caricamento | finish | publish |

Nel codice le funzioni uniche sono `toolName` / `failureText` (`src/matrix.js`) e `src/viewerText.js` per il viewer.
Rotella sul canvas: zoom sul punto sotto il puntatore (pinch compreso); Shift+rotella, frecce e PageUp/PageDown
scorrono le fette.
