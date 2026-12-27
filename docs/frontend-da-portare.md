# Front end da portare: inventario delle funzioni per componente

I web client attuali dei plugin (`nifti_viewer`, `bids_hive`, `bids_import`, `oauth2`) sono il banco di prova. Quando si
passerà al front-end definitivo, **ogni funzione di questo elenco va riportata così com'è**, con lo stesso
comportamento, gli stessi tasti, gli stessi messaggi e le stesse route REST. Le decisioni sono in `docs/piano-alfa.md`
(registro §7 e sezioni F1-F4, I1-I6, D1-D5). Aggiornare questo file a ogni funzione aggiunta o cambiata.

Stato: **fatto** = committato (in HEAD); **in corso** = non committato o in lavorazione; **pianificato** = deciso, non scritto.
Regole comuni a tutti i componenti: ogni valore nel DOM passa da escape; errori mostrati con il `message` del server;
negli URL solo id, mai nomi; testi dell'interfaccia in inglese.

# nifti_viewer: viewer a strati

Il viewer di `nifti_viewer` (NiiVue 0.65, `#nifti/compare`).

## Stato nell'app `web/` (2026-12-27)

Portato e provato con Girder finto (`web/e2e/viewer.spec.js`): strati, LUT, legenda delle etichette ed export TSV,
W/L (istogramma, numeri, Shift+trascina), 4 viste, lettere di orientamento, stato nell'URL, superfici, 1-4 pannelli con
scala e cursore collegati, P/N e selettore di soggetto e sessione, "Open image".

Portati anche: LUT scelta da un item, voce "Viewer" con scelta di un file, pagina dell'item (`#/item/:id`), rassegna di
un caso QC (`#/nifti/review`), overlay sulle superfici (nuovo, non c'è nella UI di oggi).

Lancio guidato solo dal manifest (un tool o una suite in più non chiede codice nell'app): selettori dei file dai
`roles` (modalità, min/max, auto, `after`, flag), scelta esplicita fra più immagini (`selection`), catalogo dei comandi
a pagina intera al posto del select del batch e della riga per tool nel pannello, parametri `advanced` chiusi, colonne
della matrice per i soli tool usati; in Workers: tool offerti e non assegnati, dettagli del manifest e approvazione in
blocco. Provato con una suite finta di 30 comandi (`web/e2e/suite.spec.js`).

Ancora legato ai tool storici: caselle "Panels and results" di Compute nodes, viste dei risultati di FreeSurfer e LST-AI
senza widget `metrics`, report HTML di MRIQC nel pannello, colonne della coorte.

Non ancora portato: elenco, creazione e gestione degli insiemi QC, "Parse NIfTI", ricerca nei metadati NIfTI, viewer a
fette sulla pagina dell'item, contatore dei frame 4D a parte, avviso del viewer di altri plugin.

## Visualizzazione

| Funzione | Stato | Note per il porting |
|---|---|---|
| Base + strati sovrapposti (colormap, opacità, window/level numerico) | fatto | Limite deciso: 4 pannelli, 16 strati (oggi `MAX_LAYERS` = 8) |
| Window/level con Shift+trascina | fatto | |
| Vista singola o 4 viste 2x2 stile ITK-SNAP (`multiplanarLayout` GRID) | fatto | Ordine ITK-SNAP ancora da allineare (assiale in alto a sinistra, sagittale in alto a destra, 3D in basso a sinistra, coronale in basso a destra) |
| Lettura del voxel del file (affine inversa, non la griglia della base) e "outside" | fatto | Verificata su griglie oblique, permutate, non cubiche |
| Vai a voxel o mm | fatto | Accetta numeri separati da virgole |
| Stato completo nell'URL (strati, colormap, W/L, vista, cursore) | fatto | Solo id e parametri di visualizzazione, mai nomi. Zoom e pan non salvati |
| Preset FreeSurfer (T1/norm/brain W/L; brainmask hot 40%) | fatto | |
| LUT FreeSurfer per aseg/aparc; nomi e colori da `*_dseg.tsv` BIDS | fatto | Il nome dell'etichetta compare nella lettura |
| Contorno per strato | fatto, bug in corso | Label int32/float32 (aparc+aseg) vanno convertite a 16 bit, anche per il riempimento |
| Flicker dello strato con V; tasti C, I | fatto | |
| Cache dei volumi con LRU | fatto, in corso | Il tetto deve contare la memoria decodificata (~1,5 GB), non i byte compressi |
| Indicatore "frame 1/N" per i 4D | in corso | |
| Refresh al massimo una volta per frame; caricamento degli strati in parallelo | in corso | Misure: slider con 8 strati 211 ms, apertura da URL 5,8 s |
| Doppio clic per ingrandire un riquadro; 3D disattivabile; zoom sul cursore | in corso | |
| Mirino nascondibile (tasto); interpolazione nearest/linear | in corso | |
| Schede degli strati comprimibili, pannello con scorrimento, riquadro letture che cresce | in corso | |
| Tasto per accendere/spegnere lo strato in cima (prima/dopo) | in corso | |
| URL non riscritto se uno strato non si carica | in corso | Il link deve restare ricaricabile dopo aver ottenuto l'accesso |
| Avviso di rendering software (SwiftShader, llvmpipe) e superfici spente di default | pianificato | Senza GPU NiiVue è inutilizzabile; rilevante per VDI senza GPU |
| Legenda delle etichette presenti e LUT personalizzata | pianificato | Vedi sotto |

## Navigazione fra soggetti (#41)

| Funzione | Stato | Note per il porting |
|---|---|---|
| Selettore del soggetto con ricerca (anche oltre la prima pagina) e menu delle sessioni | in corso | Etichette `sub-*` pseudonime; cambio solo con Invio o scelta da elenco |
| Precedente/successivo nell'ordine delle cartelle del dataset, tasti P/N | fatto | `e.key`, non `e.code`. Salta soggetti e sessioni senza i volumi mostrati (`firstAccepted`, riprendibile: max 50 per tasto, un secondo tasto annulla) e dice quanti ne ha saltati (`skippedNotice`, avviso passato alla vista successiva con `utils/notice.js`) |
| Rimappatura degli strati sul nuovo soggetto (sub/ses, FreeSurfer piatto, varianti `<tool>-<variante>`) | in corso | Strati mancanti elencati in un avviso |
| Indietro del browser riporta al soggetto precedente con i suoi strati | in corso | |
| Strati richiesti ricordati: uno strato assente in una sessione non si perde, torna appena un soggetto successivo lo ha | pianificato | Decisione dell'utente 2026-12-24; serve alla rassegna QC |
| Cursore relativo fra soggetti con avviso; in mm solo per lo stesso soggetto o uno `space-` comune | deciso | |
| Un solo viewer con 1-4 pannelli (immagini, etichette, superfici), colonna unica sul pannello attivo | fatto | `LayerView.js`: `this.panes`, un NiiVue per pannello; `nv/layers/surfaces` sono getter sul pannello attivo. Ogni pannello ha una copia del volume in cache (`sharedCopy`). Link: `items=`/`layers=` con un pannello, `panels=` (+`surfaces=`) con piu'. Il 3D solo con un pannello. P/N muove tutti i pannelli del soggetto attuale |
| Voce "Viewer" nel menu a sinistra: viewer vuoto che chiede di scegliere un item NIfTI/MGZ | fatto | `main.js` (wrap di `GlobalNavView`, solo con utente), `LayerView._chooseImage` (BrowserWidget con `validate` su `VOLUME_RE`), poi la route `nifti/compare?items=` |
| Scala, zoom, pan e cursore collegati fra i pannelli | fatto | `linkedPans`/`sharedFromPan` in `utils/panels.js`: stessi pixel per mm via `pan2Dxyzmm` di ogni pannello; `broadcastTo` di NiiVue non basta (copia lo zoom relativo al volume) |
| Dialogo "Open image" (O): soggetto e sessione, filtro, elenco con il tipo di ogni immagine; "New panel" e "Overlay on panel N" ("Overlay on this view" con un pannello solo) | fatto | `views/OpenImageDialog.js` sul contenitore modale del core; sostituisce il menu "Add layer" e i selettori per pannello. Invio sull'elenco = azione predefinita; il doppio clic non è ancora collegato |
| Testo del canvas senza immagini: "Open an image to start", "Loading…", motivo del mancato caricamento | fatto | `loadingText` di NiiVue (`opts`), al posto di "loading ..."; messaggio da `loadFailedText` in `utils/layers.js` |

## Superfici FreeSurfer

| Funzione | Stato | Note per il porting |
|---|---|---|
| `lh/rh.white` gialle e `lh/rh.pial` rosse come contorno sulle fette | fatto | `NVMesh.readMesh` + shader `Crosscut` 0,5 mm nelle fette, `Phong` pieno nel 3D (scelto a ogni `drawMesh3D` dal flag is2D, `meshXRay` 0,4 tranne durante il picking); solo base allineata agli assi, solo stesso sub/ses; controllo del magic del file |
| Superfici come freeview: tutte quelle della sessione, su qualunque base | fatto | Col `cras` valido nel footer in coordinate scanner su ogni base allineata (anche il T1w grezzo), con nota; senza `cras` solo sulla base FreeSurfer della propria ricostruzione (`c_ras` della base); accese da sole solo sulla propria ricostruzione; su base obliqua, con superfici accese, fette nello spazio scanner (`setSliceMM(true)`) con nota; in ogni pannello, solo del suo sub/ses |
| Clic nel 3D sposta il mirino | fatto | Clic senza trascinare (< 4 px) nel riquadro 3D → `uiData.mouseDepthPicker`; NiiVue 0.65 lo fa solo col doppio tocco |

## QC e rassegna (#42, #43)

| Funzione | Stato | Note per il porting |
|---|---|---|
| Preset "QC recon-all" in un clic (T1, brainmask, aparc+aseg, superfici) | pianificato | Preset dichiarati dal manifest (widget `layers`), disegnati dal viewer |
| Insiemi QC (`#bids_hive/qc`, voce "QC" del menu): elenco (nome, stato, casi, non visibili, miei esiti), Start review sul primo caso da fare | fatto (v1) | `GET bids_hive/qc`, `GET qc/:id`, `GET qc/:id/cases`; i casi non leggibili spariscono (solo il conteggio `hidden`) |
| Creazione da regola BIDS: dataset, suffisso base, overlay (suffisso, pipeline, entità, ruolo), nome, motivi extra; Preview obbligatoria prima di Create | fatto (v1) | `POST bids_hive/qc` con `dryRun`; mancanti e ambigui elencati col motivo, mai indovinati; max 2000 casi |
| Creazione da batch ("From a batch"): elenco delle proprie batch, motivi extra, Preview obbligatoria con casi, mancanti col motivo e sessioni nascoste | fatto (v1) | `GET bids_hive/batch`, `POST bids_hive/qc` con `source=batch`, `batchId`; strati e motivi dal blocco `qc` del manifest approvato (400 senza); solo creatore della batch o admin |
| Gestione del creatore: valutatori (login), Close set con conferma in pagina | fatto (v1) | `PUT qc/:id/raters`, `PUT qc/:id/close`; chiusura irreversibile; la lista attuale dei valutatori non è ancora restituita |
| Pannello QC: pass / fail / review, motivi multipli (fail ne richiede uno), nota, Save (Ctrl+Invio) per nota e motivi, storico | fatto (v1) | `POST qc/:id/case/:caseId/outcome` con `revision` (409 se i file sono cambiati: Reload case che conserva la nota); insieme chiuso 400; cieca: il valutatore vede solo i propri esiti finché l'insieme è aperto, il creatore tutti |
| Modalità rassegna `#nifti/review?set=&case=`: caso n di N, nomi file e convenzione radiologica visibili, esito bloccato finché gli strati obbligatori non sono caricati, flicker A/B (F) | fatto (v1) | Tasti 1/2/3 salvano senza avanzare, spazio successivo, Z precedente; niente altri file, soggetti, drag and drop né LUT; dati da una sorgente registrata da bids_hive nel registry (`registerReviewSource`) |
| Export CSV di un insieme (link "Export CSV" per riga) | fatto (v1) | `GET qc/:id/export` col cookie; niente nota; a insieme aperto solo i propri esiti, il creatore tutti; colonna `rater_login` solo se leggibile |
| Scrittura in `derivatives/qc/` (creatore, insieme chiuso) con conferma in pagina: destinazione, file, chi li leggerà | fatto (v1) | `POST qc/:id/derivatives`; 403 se il creatore non legge tutti i casi, 409 su tabelle di un altro insieme o senza sidecar |
| Blocco `qc` nei manifest (unità, strati, report, motivi) | fatto (v1) | `qc_manifest.py`; strati e motivi usati dagli insiemi da batch; `report` non ancora usato |
| Rassegna: prefetch, superfici, report, insiemi da TSV, mosaico di triage | pianificato | Passi S2 e V2 del QC v1 |

## Etichette e LUT personalizzata

| Funzione | Stato | Note per il porting |
|---|---|---|
| Legenda delle etichette presenti nello strato: colore, indice, nome, voxel e mm³; ricerca per nome o indice; Show/Hide dei filtrati e "Show only matches" (es. i due ippocampi); clic sul nome = centroide agganciato al voxel più vicino e isolamento (secondo clic ripristina); `unknown N` sempre visibili; export TSV lato client | fatto (viewer a strati) | `utils/labels.js` (`labelStats`, `legendEntries`, `hideInLut`, `maskLabels`); col contorno le nascoste passano da una copia mascherata (NiiVue disegna il bordo anche con alpha 0). Nascoste non nell'URL |
| "Show all" (rende visibili tutte le etichette e pulisce la ricerca); "Show legend (N)" / "Collapse legend (N)" al posto di "Labels" / "Hide labels" | fatto | `_legendShowAll`; colonne voxel e mm³ senza a-capo (CSS `.num`) |
| LUT personalizzata scelta da un item Girder: `*_dseg.tsv` BIDS, `FreeSurferColorLUT.txt`, descrizione etichette ITK-SNAP | fatto (viewer a strati) | Formato riconosciuto dal contenuto (`parseLut`); `lutItemId` nell'URL per strato; priorità: LUT scelta > `dseg.tsv` accanto o nelle cartelle superiori > FreeSurfer; caricamento dal viewer e editor dei colori non previsti |

# nifti_viewer: pagina dell'item

| Funzione | Stato | Note per il porting |
|---|---|---|
| Viewer 2D a fette sulla pagina dell'item (solo item con campo `nifti`) | fatto | Slider, prima/precedente/successiva/ultima, rotella sullo slider, play/pausa con intervallo che accelera |
| Orientamento assiale/coronale/sagittale, contatore "Axial: n / N" | fatto | |
| Zoom +/-, reset, auto-levels; pannello Window/Level richiudibile con slider | fatto | |
| Tabella metadati: header NIfTI (dimensioni, voxel mm), metadati dell'item, sidecar JSON BIDS | fatto | Sidecar letto con `file/:id/download`; #30: `_loadJsonMetadata` chiamato due volte |
| Pulsante "Open in viewer" verso `#nifti/compare?items=<id>` (sostituisce "Add layer") | fatto | |
| "Open in viewer" per volumi senza metadati NIfTI (`.mgz`) | fatto | Riconoscimento con `VOLUME_RE` sul nome |
| "Parse NIfTI" nel menu azioni dell'item (solo WRITE) | fatto | `POST item/:id/parseNifti`; errore = `message` del server |
| Modalità di ricerca "NIfTI metadata search" nel campo di ricerca di Girder | fatto | `SearchFieldWidget.addMode('nifti', ['item'])` |
| `NiftiWidgetRegistry`: slot per widget di altri plugin (id, title, component, priority, `shouldRender(item)`) | fatto | `window.GirderPlugins.NiftiWidgetRegistry` + evento `nifti_viewer:widgets:register` (plugin caricati prima o dopo); unico aggancio fra plugin, da conservare come API |

# bids_hive: pannelli, lancio, risultati

## Comparsa dei pannelli

| Funzione | Stato | Note per il porting |
|---|---|---|
| Pannello di sessione sulle cartelle `ses-*` con almeno un NIfTI | fatto | Risale fino a 3 livelli; montaggio sia da `g:hierarchy.route` sia da URL diretto (wrap di `HierarchyWidget.initialize`); un montaggio alla volta, l'ultima navigazione vince |
| Pannello batch sulle cartelle `sub-*` e sulle radici con `dataset_description.json` | fatto | Esclusivo con quello di sessione; link "Cohort view" nell'intestazione |
| Modo per livello (dataset, subject, session, item): open / collapsed / hidden | fatto | `GET bids_hive/widget_settings` (`diadema.panel_modes`); default open/collapsed/collapsed/hidden |
| Pannello chiuso con riassunto dei badge nell'intestazione, clic per aprire | fatto | |
| Comandi di lancio nascosti a chi non è abilitato | fatto | `can_launch`; testo "Running tools is restricted to users enabled by the administrator"; il permesso vero è del server |
| Pannello dell'item NIfTI in sola lettura (badge e polling, niente lancio) | fatto | Modo `item` hidden di default |
| Voce "Cohort" nella barra di navigazione (solo utenti loggati) | fatto | |

## Lancio di sessione

| Funzione | Stato | Note per il porting |
|---|---|---|
| Elenco dei tool a scelta singola con badge di stato | fatto | Tool senza manifest approvato nascosti (tranne MRIQC) se la sessione non ha già un loro stato (#10) |
| Tool da manifest approvato (`GET bids_hive/tools`), anche quelli non storici | fatto | Una richiesta per pagina; errore = definizioni statiche; i tool `level: session` solo da manifest in coda |
| Run / Cancel / Force reset / Advanced | fatto | `POST bids_hive/session/:id/run/:tool`, `.../cancel/:tool`, `.../reset/:tool` (reset solo per job bloccato in cancelling, con conferma); Run bloccato se il tool è attivo |
| Lancio sul soggetto senza sessioni: pannello "BIDS subject (sub-XX)" con gli stessi comandi della sessione | fatto | Stesso modulo di lancio; l'anteprima del participant label usa la regola del server; 400 mostrati col messaggio del server (`bids.py` `unit_error`) |
| Form dei parametri dal manifest (enum, enum multiplo, integer/float con min/max, boolean, flags) | fatto | Mai testo libero (`extraFlags` tolto se il manifest non lo dichiara); liste come JSON; Advanced chiuso = default del manifest |
| File della sessione: caselle per MRIQC, scelta T1w/T2w (FreeSurfer) e T1w/FLAIR (LST-AI) | fatto | `GET bids_hive/session/:id/files`; obbligatori marcati con `*` |
| Anteprima del participant label (manuale, da nome file, da cartella, fallback) | fatto | `GET bids_hive/session/:id/participant_label?hint=`; vuoto = lo risolve il server |
| Scelta della radice dei derivati | tolta (non da portare) | La radice e' solo il dataset BIDS piu' vicino alla sessione; niente campo nel modulo di lancio; il server accetta `derivativesRootId` solo se coincide (compatibilita' API) e rifiuta il lancio fuori da un dataset BIDS o dentro un dataset derivato |
| "Logs" in testa: per l'ultimo job di ogni tool data, stato, id breve, file in `derivatives/<tool>[-<variante>]/logs/` (pagina item) e log del job; riga "Results shown here" se i risultati sono di un run precedente | fatto | `views/logs.js`; `GET bids_hive/folder/:id/jobs` + REST del core (permessi dell'utente); log del job solo a proprietario e admin; anche nel pannello item e nel widget risultati; il job si apre in cima alla pagina |
| Nome della variante (campo comune a tutti i tool) | in corso | F4: alfanumerico, vuoto = impronta; con nome si mandano solo i parametri cambiati (`launchParams`); nome già usato con parametri diversi = 400 con le differenze |
| Dry-run prima del lancio e conferma di sostituzione | in corso | `dryRun: true`; se ci sono risultati: sessioni, cartella, data e job dell'ultimo run, file modificati fuori dai job; conferma = `replace: true` |
| Messaggi del lancio: job id e cartella dei risultati; avvisi del server come alert gialli | in corso (cartella) | Errore = `message` del server per 12 s |
| Polling dello stato dopo il lancio e ripresa al ricaricamento | fatto | 15 s dopo il lancio, 8 s alla ripresa, max 120 giri poi "Check the Jobs panel" |
| Stato per variante nel pannello; rinomina e cancellazione della variante | pianificato | F4 passo 2 |
| Apertura di `#nifti/compare` dai risultati | pianificato | #33, widget `viewer` dopo F4 |

## Risultati (widget nel pannello dell'item di nifti_viewer)

| Funzione | Stato | Note per il porting |
|---|---|---|
| Widget "BIDS Hive" nel `NiftiWidgetRegistry` (priorità 15) se l'item ha `results` di un tool | fatto | |
| Widget `metrics` del manifest: campi con unità e formato, avviso ⚠ oltre `warn_above`/`warn_below`, "Lower/Higher is better", altre metriche in "All metrics" | fatto | Insieme chiuso di widget: `metrics`, `files` |
| Widget `files`: link alle pagine Girder dei derivati per suffisso (report HTML MRIQC, `.stats` e log recon-all, maschere e TSV LST-AI) | fatto | Mai aperti inline; i log di ogni tool sono in "Logs" |
| Viste scritte a mano per i risultati vecchi (Celery, senza `metrics`) | fatto | Da portare solo finché esistono quei risultati |
| Dicitura "Research results, not a diagnosis" per LST-AI | fatto (parziale) | Presente nella vista vecchia e in coorte, assente nel widget `metrics` del manifest LST-AI |
| Stato esteso per tool (Completed, Running, Error...) | fatto | Vocabolario unico in `status.js` |

## Batch

| Funzione | Stato | Note per il porting |
|---|---|---|
| Riepilogo per tool: completate, in corso, da fare, fallite (a parte, non fra quelle da fare) | fatto | `GET bids_hive/batch/targets?folderId&toolId`, solo tool lanciabili (#28) |
| Dialogo di lancio in 2 passi: sessioni, poi parametri | fatto | Filtro per soggetto/sessione, "hide completed", seleziona tutto, Shift per intervalli; sessioni attive non selezionabili |
| Soggetto misto nel batch (`ses-*` e cartelle di dati dirette): avviso giallo nel pannello e nella finestra, le sessioni partono | fatto | `GET bids_hive/batch/targets` restituisce `warnings`; l'elenco delle cartelle escluse è nel messaggio |
| Soggetto senza sessioni nel batch: una riga per soggetto, colonna Session "—" | fatto | `targets[].session_label` null; stessa regola in coorte e nel log |
| Parametri come nel pannello di sessione, senza scelta dei file per sessione | fatto | "Skip sessions already completed" (default sì), "Force a re-run" |
| Variante e dry-run con conferma di sostituzione anche nel batch | in corso | Nel batch le sessioni con risultati si saltano senza `replace` |
| Esito del lancio: in coda, saltate, fallite (riepilogo che resta nel dialogo) | fatto | `POST bids_hive/batch/run/:tool` (JSON); tetto `_MAX_BATCH_TARGETS` dal server (`max_targets`) |
| Monitor del batch: barra, conteggi per stato, tabella soggetto/sessione/stato/avanzamento | fatto | `GET bids_hive/batch/:id/status` ogni 6 s, backoff fino a 30 s, 404 = batch sparito; riagganciato dopo il reload (`localStorage` `diadema.batch.<rootId>`) |
| Cancel all del batch con conferma | fatto | `POST bids_hive/batch/:id/cancel`; "N jobs cancelled (M not active)" |
| Batch su più dataset | pianificato | #26, dopo F4 |

## Coorte (`#bids_hive/cohort[/:rootId]`)

| Funzione | Stato | Note per il porting |
|---|---|---|
| Filtri: dataset, soggetti, sessioni, datatype, suffix, sex, group, handedness, stato per tool | fatto | `GET bids_hive/cohort/datasets` per il menu (#25, in corso lato server); filtri con ritardo di 400 ms |
| Intervalli numerici (età, IQM MRIQC, lesioni LST-AI) in "Numeric ranges" | fatto | Colonne come `_NUMERIC` del server (#27, duplicato); età 90 = 90+ |
| Filtri nell'URL (ricarica, segnalibro, indietro) | fatto | `router.navigate(..., {replace: true})`, solo filtri e id |
| Tabella paginata (50 righe), ordinamento per colonna, link a immagine e sessione | fatto | Colonne primarie a 1280 px, "Show all columns" per metriche, entità, percorso e `variant_<tool>` (#29) |
| Colonne LST-AI marcate "research" e dicitura "Research results, not a diagnosis" | fatto | |
| Export CSV e TSV dei filtri correnti | fatto | `GET bids_hive/cohort/export?format=` (streaming) |
| Soggetto senza sessioni in coorte: riga con sessione "—", stato letto dalla cartella del soggetto | fatto | `cohort.py`; l'export è uguale alla tabella |
| Coorti salvate: salva con nome, elenco, riapri, elimina con conferma | fatto | `POST|GET bids_hive/cohort/saved`, `DELETE .../saved/:id`; riapertura con `cohortId` (accessi ricontrollati); "Do not use patient data in the name" |
| Coorte salvata come query condivisa col gruppo | pianificato | #38 |
| Lancio dalla coorte ("Review launch…") nel dialogo batch con le sessioni preselezionate | fatto | Un solo dataset per batch; immagini fuori da `ses-` escluse; sessioni attive fuori dal conteggio; oltre `max_targets` = "Narrow the filters"; monitor sotto la tabella |
| Colonna e filtro QC `qc_<tool>` | pianificato | #42 (valore chiuso, mai note) |

## Amministrazione (Admin → Plugins → BIDS Hive → Configure)

| Funzione | Stato | Note per il porting |
|---|---|---|
| Widget dei risultati: tool mostrati e campi MRIQC/FreeSurfer | fatto | `diadema.widget_enabled`, `widget_fields_*`; con un manifest approvato i campi li decide il manifest |
| Modo dei pannelli per livello | fatto | |
| Utenti abilitati al lancio (ricerca per login, aggiungi, togli) | fatto | Lista vuota = chiunque abbia READ sulla sessione e WRITE sui derivati; admin sempre |
| Worker: nome, modo push/pull, URL, tool, abilitato, secret | fatto | `GET|PUT bids_hive/settings`; secret generato al salvataggio, mostrato una volta (la GET dà solo `hasSecret`); rigenerare + salvare per revocare; `http` solo per host interni |
| Test del worker: stato o ultimo contatto (pull, automatico), versione, tool | fatto | `POST bids_hive/workers/test` |
| Manifest offerti: versione, comando, digest; Approve se nuovo o cambiato | fatto | `POST bids_hive/workers/manifest/approve` (name, tool, digest); senza approvazione FreeSurfer/LST-AI non si lanciano, MRIQC usa il task interno |

# bids_import: upload e scheda del dataset

| Funzione | Stato | Note per il porting |
|---|---|---|
| Pulsante "BIDS" e voce "Upload BIDS dataset here" nelle cartelle e collection con WRITE | fatto | Nascosto dentro un dataset indicizzato (sì in `derivatives/`), antenati dal breadcrumb |
| Scelta della cartella del dataset e anteprima (soggetti, sessioni, datatype, file, dimensione) | fatto | `webkitdirectory`; file di sistema e nascosti esclusi; avvisi senza `dataset_description.json` o `sub-*`; niente drag and drop né zip |
| Nome del dataset alla destinazione, modificabile | fatto | Controllato dal server |
| Upload nello staging con avanzamento, Stop e Retry dal byte ricevuto | fatto | `POST bids_import/staging`, `FileModel` di Girder; un file alla volta, chunk ≥ 5 MB; chiudere la finestra ferma l'upload |
| Ripresa di uno staging non pubblicato della stessa cartella e destinazione | fatto | File con stesso nome e dimensione saltati; casella per ricominciare |
| Controllo della struttura come avvisi raggruppati per codice | fatto | `GET bids_import/staging/:id/check`; non bloccano |
| Validazione bids-validator facoltativa nella finestra | fatto | Pulsante solo se il manifest `bids-validator` è approvato; `POST bids_import/dataset/:id/validate`; mai bloccante: saltarla = non premere |
| "Publish dataset" (promozione) e apertura del dataset | fatto | `POST bids_import/staging/:id/promote`; 403 se il sottoalbero ha cartelle che l'utente non amministra |
| Defacing opzionale | pianificato | I6, strumento da scegliere (pydeface o mri_deface); nessuna traccia nella UI |
| Scheda del dataset sopra la cartella radice indicizzata: tipo, versione BIDS, metadati, link solo http(s)/DOI | fatto | `GET bids_import/dataset/:id`; sopra i pannelli di bids_hive |
| Partecipanti come barre, mediana/IQR | fatto | Solo aggregati (D5) |
| Derivati in `derivatives/` (prime 100 cartelle) e "Derived from" nei derivati | fatto | |
| README e CHANGES come testo semplice | fatto | Oltre 256 KB o item con più file: solo link |
| Generated by, Source datasets | fatto | |
| Sezione Validation: stato, errori/avvisi, primi codici, Validate / Validate again / Cancel | fatto | `GET .../validation`, `POST .../validate[/cancel]`; aggiornamento ogni 5 s durante la validazione; solo con WRITE e validatore approvato |
| "Re-read files" (riindicizza) | fatto | `POST bids_import/dataset/:id/index`, solo WRITE |

Nell'app nuova (`web/`, tappa 1a, provata con un Girder finto): elenco dei dataset, testata (tipo, accesso,
licenza, DOI e "How to acknowledge" in "Cite", stato della validazione) e tabella delle unità. **Ancora da portare
dalla scheda:** metadati completi e link, partecipanti, derivati e "Derived from", README e CHANGES, Generated by e
Source datasets, Validate/Cancel con i codici, "Re-read files", upload.

Tappa 1b (app nuova, Girder finto): nella pagina del dataset la sezione "Derivatives"; per sessione i file con
sidecar e parametri, download del singolo file, report MRIQC e log in sola lettura. **Ancora da portare:** lancio,
annullamento, metriche e widget dei risultati, viewer.

Tappa 1c (app nuova, Girder finto): upload BIDS con staging, ripresa, controlli, validazione facoltativa e
pubblicazione. **Differenze:** destinazione solo collezioni, cartelle personali e `derivatives/`; "Stop" è diventato
"Pause".

Correzioni della tappa 1 (2026-12-27, Girder finto): codici della validazione da elenco e pagina; posizione del dataset
nell'elenco; link al dataset grezzo ed elenco dei file di un derivato; riga di errore del log, versione del tool e
percorso in `derivatives/` nel pannello di sessione; file rimasti nello staging elencati e rimovibili prima di
pubblicare. **Ancora da portare:** Validate/Cancel di un dataset già pubblicato, versione del tool nella matrice (serve
il server), download in blocco.

Scheda del dataset (2026-12-27, app nuova, Girder finto): scheda "About this dataset" nella pagina del dataset (nei
derivati sopra i file, con "Derived from"): metadati di `dataset_description.json` e link solo http(s)/DOI,
partecipanti aggregati, README e CHANGES, Generated by, Source datasets, BIDS Validator con Run/Cancel e codici,
"Re-read files". Nel pannello di sessione "Image metadata": entità del nome, header NIfTI, campi di acquisizione del
sidecar. Sostituisce gli "Ancora da portare" della scheda qui sopra. **Restano:** defacing (pianificato), la scheda
su cartelle non radice (nessuna), l'aggiornamento dello stato di validazione in testata senza aprire la scheda.

Tappe 1 (chiusura) e 2 (2026-12-27, app nuova, Girder finto). **Fatto:** download di dataset (con o senza
derivatives/), sessione, selezione, cartella, collezione e file; upload di file qualunque in una cartella; permessi
di cartelle e collezioni (utenti, gruppi, pubblico, sottocartelle); navigazione di collezioni e cartelle; lancio dal
pannello di sessione con parametri dal manifest, dry-run, conferma, annullamento e reset, `can_launch` e
`panel_modes: hidden`; tabella riletta ogni 8 s se ci sono job; avanzamento, log e metriche (widget `metrics`);
pagine Jobs e Job. **Restano:** creare, rinominare, spostare e cancellare cartelle e item; widget `files` e viste QC
dei risultati; modo `collapsed` dei pannelli; batch (tappa 4); download di elenchi oltre ~250 cartelle (serve il POST
di `resource/download`).

Nell'app nuova (`web/`, tappa 4, 2026-12-27, Girder finto): portate tutte le funzioni di **Batch** e **Coorte**
qui sopra marcate "fatto", compresi variante e dry-run con conferma di sostituzione. **Differenze:** la scelta delle
sessioni è quella della tabella del dataset (niente "hide completed": c'è "Skip sessions already completed" e il filtro
per stato); il lancio si fa dalla tabella del dataset radice, non dalla pagina di una cartella `sub-*` (si filtra per
soggetto); batch riagganciato dall'URL; "Your batches" elenca anche i batch di tutti i dataset. **Restano:** batch su
più dataset (#26), coorte condivisa (#38), colonna QC (#42). La versione dei risultati per variante è fra "Show all
columns".

Nell'app nuova (`web/`, tappa 6, 2026-12-27, Girder finto): portata tutta la configurazione di bids_hive
(`/plugins/bids_hive/config`). **Differenza:** il secret di un worker non si rilegge, si mostra solo alla creazione o
alla rigenerazione. Portati anche: account (profilo, password, chiavi API), utenti, gruppi, cartelle personali,
recupero password e verifica email, registrazione, impostazioni di Girder, provider OAuth
(`/plugins/oauth/config`, client secret solo in scrittura), assetstore (sola lettura), job di tutti. **Restano:** OTP,
creazione e modifica degli assetstore, politica di creazione delle collezioni, tabella delle route, elenco delle altre
sessioni (Girder non lo espone), impostazione "Add to group" per singolo gruppo, quota e plugin di terzi.

# Core di Girder e chiusura della UI classica

Stato nell'app `web/` al 2026-12-27 (Girder finto). Questa tabella sostituisce i "Restano" scritti sopra per le voci
che elenca.

| Funzione | Stato | Note |
|---|---|---|
| Insiemi QC: elenco, Start review, Export CSV, creazione da regola o batch, valutatori, chiusura, `derivatives/qc` | fatto | `/bids_hive/qc` |
| Cartelle e collezioni: creare, rinominare, cancellare (conferma con i conteggi, attesa del job); item: rinominare, cancellare | fatto | oltre 200 cartelle il conteggio dice "at least" |
| "Parse NIfTI" | fatto | pagina dell'item, "Read NIfTI header again" |
| Lista job: job di sistema nascosti, dataset e sessione, filtri, maschera delle etichette | fatto | filtri sui job caricati (200 per volta) |
| OTP dell'account | fatto | senza codice QR (nessuna libreria): chiave e link `otpauth:` |
| Assetstore: creare (filesystem, S3), modificare, rendere corrente | fatto | il secret S3 non compare; se non se ne scrive uno nuovo si rimanda quello salvato |
| Policy di creazione delle collezioni | fatto | in Settings. "New collection" è visibile a tutti: la policy non è leggibile da un non admin |
| Swagger (`/api/v1`) dal menu admin | fatto | |
| Configurazione di bids_hive, oauth2, homepage | fatto | Compute nodes, Sign-in providers, Appearance |
| Configurazione di bids_import e nifti_viewer | niente da portare | non hanno impostazioni |
| Spostare e copiare cartelle e item; rinominare o cancellare i singoli file di un item | da fare | |
| Metadati (chiave/valore) e descrizione di cartelle, item e collezioni | da fare | |
| Ricerca globale e "NIfTI metadata search" | da fare | |
| Cancellazione degli assetstore, import da assetstore | da fare | oggi dall'API |
| Elenco dei plugin, tabella delle route, quota e plugin di terzi | da fare | |
| Impostazione "Add to group" per singolo gruppo | da fare | |
| Download di elenchi oltre ~250 cartelle (POST di `resource/download`); oltre 500 elementi per cartella | da fare | |
| Viewer a fette sulla pagina dell'item | sostituito | "Open in viewer" |

# oauth2

| Funzione | Stato | Note per il porting |
|---|---|---|
| Pulsanti dei provider in login e registrazione, token da `?girderToken=` salvato e tolto dall'URL; pagina di configurazione admin | fatto | Provider intoccati per decisione dell'utente |

## Personalizzazione dell'istanza

| Funzione | Stato | Note |
|---|---|---|
| Nome, contatto, privacy, colore, testi di homepage, banner, collezione di atterraggio | portata in `web/` | `/admin/customize`; §13 del progetto |
| Logo di homepage | portata in `web/` | carica, sostituisce, toglie; PNG o JPEG fino a 200 KB |
| Registrazione e recupero password | portata in `web/` | tappa 6 |

