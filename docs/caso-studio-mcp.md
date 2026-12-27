# Caso studio: server MCP per NeuroGirder

La sezione 2 (proposta tecnica) sarà dell'architetto, che parte dal parere qui sotto.

Proposta (2026-12-26): un server MCP (Model Context Protocol) per Girder e per ciò che il progetto produce, così che un
assistente AI (es. Claude) lavori sulla piattaforma per conto del ricercatore: trovare dataset, soggetti e sessioni,
leggere metadati BIDS, lanciare e seguire i tool, leggere risultati, coorte e QC.

Stato: solo analisi, nulla di implementato né provato. Basata su README e codice di `girder-bids-client`, sulle rotte
di `bids_hive` e `bids_import`, sulla guida.

## 1. Parere del ricercatore

### In breve

Sì, ma solo come assistente che **legge, riassume e prepara**. Per lanciare da solo, no. E va detto: un assistente con
un terminale usa già `girder-bids --json`. Un server MCP si giustifica solo se fa ciò che il terminale non garantisce:
filtrare quello che arriva al modello, non mostrargli il token, imporre la conferma sui lanci e lasciare traccia. Se è
solo un involucro di `girder_client`, non lo installo.

### Per cosa lo userei (in ordine di valore)

1. **Capire i fallimenti di un batch.** "Perché 7 sessioni di recon-all sono fallite? Raggruppale per causa e dimmi quali
   rilanciare e con che opzioni." Oggi: `BatchFailed.failed`, poi `run.log()` una per una.
2. **Stato del lavoro, anche dei colleghi.** "Su ds001 a quali sessioni manca MRIQC o FreeSurfer? Qualcuno ha già
   lanciato con `-3T`, e con quale variante?" (`history`, stati delle sessioni, `job/stats`).
3. **Preparare un lancio.** "MRIQC sulle T1w che non ce l'hanno, con `--nprocs 4`." Mi aspetto l'elenco delle unità, il
   comando equivalente, le saltate con il motivo, i conflitti di variante; poi confermo io.
4. **Coorte e outlier.** "T1w con `mriqc_cjv` oltre il 95° percentile del dataset, divise per gruppo, e salta fuori se sono
   tutte di un sito o di un protocollo." I percentili li calcola il server o uno script, non il modello.
5. **Riconciliare numeri.** "Quante sessioni hanno volume di lesione LST-AI > 10 mL e anche QC MRIQC buono? Dammi il
   CSV sul mio disco." Utile se il CSV va su file e il modello vede solo conteggi.
6. **Scrivere i Metodi.** "Versioni dei tool, parametri e variante usati per questi derivati" (solo da provenienza,
   con il job id).
7. **Domande sulla piattaforma.** "Che parametri ha `lstai`?" (manifest approvato).

Non lo userei per:

- guardare le immagini o dare un esito di QC: decide una persona nel viewer;
- giudizi clinici ("questo soggetto ha lesioni nuove?"): LST-AI è dichiarato ricerca, non diagnosi;
- statistica sui dati: scarico e lavoro in pandas o R, dove il numero è quello del file;
- caricare dataset: `girder-bids upload` è già un comando, e l'errore di cartella non deve farlo un modello;
- pipeline ripetitive: uno script con un ciclo è deterministico, gratis e rileggibile.

### Strumenti che mi servono

Pochi, con nomi BIDS, sopra le API di `girder_bids`. Nessuno strumento generico "chiama questa rotta REST".

Lettura (senza conferma):

| Strumento | Fa | Restituisce |
|---|---|---|
| `list_datasets(name?)` | dataset leggibili | id, nome, n. soggetti e sessioni, stato di validazione |
| `describe_dataset(ds)` | struttura e partecipanti | datatype e suffissi per conteggio, solo aggregati di `participants.tsv` |
| `find_sessions(ds, filtri)` | coorte (stessi filtri della pagina web) | **conteggio** e id di cartella; pseudonimo ed età/sesso per riga solo se abilitati |
| `list_tools()` / `describe_tool(tool)` | manifest approvati | parametri con nome Python e flag CLI, default, limiti, risorse |
| `job_history(ds o sessione, tool?)` | chi ha lanciato cosa | job id, tool, stato, parametri, versione, variante, date |
| `status(job_id o batch_id)` | avanzamento | stato, percentuale, conteggi per stato, posizione in coda |
| `job_errors(job_id o batch_id)` | log dei falliti, oscurato e troncato | ultime N righe, raggruppate per errore simile |
| `get_results(sessione, tool, chiavi)` | IQM, stats di recon-all, lesioni | solo le chiavi chieste, con unità, variante, versione, job id |
| `summarize_metric(ds, metrica, per?)` | calcolo sul server | n, mancanti, mediana, quartili, outlier (id) |
| `qc_progress(ds)` | review set (alpha) | conteggi per esito, chi manca; mai scrive esiti |

Scrittura (sempre con conferma mia):

| Strumento | Fa | Restituisce |
|---|---|---|
| `plan_run(tool, bersaglio, params, variant?)` | prova a secco, non lancia | unità, saltate e perché, comando, ore-CPU stimate, `plan_id` |
| `submit_run(plan_id)` | esegue esattamente quel piano | batch id, job id |
| `export_table(filtri, percorso)` | CSV/TSV sul mio PC | percorso, righe, colonne; non il contenuto |
| `viewer_link(sessione)` | URL del viewer | un link; l'immagine la guardo io |

`plan_run` non esiste oggi: il client e le rotte non hanno una prova a secco né una stima dei costi. Serve lato server,
perché le regole di salto e di variante stanno lì. Le stats di FreeSurfer non sono fra le colonne della coorte (ci sono
solo alcuni IQM di MRIQC e i due valori di LST-AI): `summarize_metric` sulle stats è lavoro nuovo.

Risorse in sola lettura: descrizione del dataset (`dataset_description.json`, `participants.json`), manifest dei tool,
report di validazione, scheda di un job (parametri, versione, stato), provenienza di un derivato, pagine della guida.
Log e stats vanno bene dagli strumenti qui sopra, filtrati. **Non** risorse: NIfTI, report HTML di MRIQC (contengono
immagini della testa), surface, `participants.tsv` grezzo, sidecar JSON interi.

### Cosa non deve fare da solo

- Lanciare, rilanciare o usare `force`/`replace`: conferma per ogni piano, con il numero di job. Sopra una soglia
  (es. 10 job o 24 ore-CPU) conferma scrivendo il numero. "Rilancia i falliti" è comunque un lancio.
- Cancel e reset: `cancel` annulla il job corrente della sessione, che può essere stato rilanciato da un collega.
- Cancellare, spostare, rinominare, cambiare permessi, rendere pubblico, creare chiavi API, toccare impostazioni,
  worker o approvazione dei manifest: questi strumenti **non devono esistere** nel server.
- Scaricare immagini o derivati, montare cartelle: fuori dal perimetro dell'MCP. Se li voglio, do il comando io.
- Scrivere metadati, esiti di QC, coorti salvate senza conferma.

La conferma deve stare nel server o nel client MCP, non in una frase del prompt. Un'autorizzazione "consenti sempre"
su `submit_run` la annullerebbe: il server deve poter pretendere la sua.

### Preoccupazioni

**Dati clinici.** Tutto ciò che uno strumento restituisce va al fornitore del modello, di norma fuori dall'istituto.
Prima di usarlo su pazienti serve sapere se è permesso (DPO, contratto) oppure se il modello è ospitato in istituto.

- Default: conteggi, aggregati, id Girder, nomi di tool e parametri. Anche `sub-XX` è un dato pseudonimo, non anonimo:
  meglio alias del server, con la corrispondenza che resta da me.
- Per riga, solo se l'admin lo abilita per quel dataset. Aggregati con gruppi piccoli (es. meno di 5) soppressi.
- L'oscuramento del client (`redact`) copre solo le forme `sub-…`/`ses-…` nei messaggi d'errore. Non copre nomi di file
  senza quel prefisso, nomi di dataset, date di acquisizione, percorsi e `InstitutionName` nei log e nei sidecar.
  Meglio liste di campi ammessi che espressioni regolari.
- Log, sidecar, nomi e descrizioni sono testo scritto da altri: possono contenere istruzioni per l'assistente
  (prompt injection). Vanno trattati come dati, e nessuna conferma può venire da lì.

**Permessi.** Agisce con la mia identità, mai da admin; il server rifiuta di partire con un account admin. Di default una
chiave API Girder con solo lettura dei dati, e una seconda, con scrittura, solo per chi abilita i lanci. Da verificare:
`GET bids_hive/tools` è `@access.user` senza scope, quindi con una chiave limitata probabilmente risponde "accesso
negato"; lo stesso va controllato per log e job. La chiave sta nell'ambiente del server MCP, mai nella conversazione.
Con READ vedo lo storico dei job dei colleghi: l'assistente non deve riportarne i nomi se non lo chiedo.

**Costi.** recon-all costa ore per sessione: un "fallo su tutto" interpretato male occupa il cluster per giorni. Servono
tetto di job per richiesta, budget per utente sul server e nessun ciclo automatico "fallito, rilancio". Anche i token:
log e tabelle interi costano, quindi risposte paginate e troncate.

**Riproducibilità.** Ogni azione deve dire che è passata dall'assistente: nel job `via: mcp`, modello, versione del
server, `plan_id`; in locale un registro delle chiamate (strumento, argomenti, job id, esito) e l'equivalente
`girder-bids run …` per rifarlo senza assistente. La conversazione non è una fonte per i Metodi: lo è la provenienza.

**Numeri inventati o sbagliati.** Il rischio peggiore è silenzioso: unità confuse (mL e mm³), sinistra e destra
scambiate, varianti o versioni mescolate, sessioni mancanti contate come zero. Quindi: calcoli nel server, ogni valore
con unità, job id e variante, mancanti sempre dichiarati, errore se si mescolano varianti senza chiederlo. Nessun numero
va in un articolo senza essere riletto dal CSV.

### Cosa mi farebbe preferirlo a `girder_bids` in un notebook

1. La diagnosi di un batch fallito in una domanda, con le cause raggruppate e il comando per rilanciare.
2. La risposta a "cosa è già stato fatto e cosa manca" su un dataset senza scrivere cicli.
3. `plan_run` che dice prima quante unità, cosa salta, quante ore; lancio solo dopo il mio sì.
4. Ogni risposta riproducibile: accanto al risultato, il comando o le tre righe di Python che lo ottengono.
5. Sola lettura e niente dati per riga di default, verificabile dall'admin: altrimenti non posso usarlo sui pazienti.

Resto nel notebook per analisi, figure, pipeline ripetute e tutto ciò che finisce in un articolo. Abbandonerei l'MCP se
chiedesse conferme anche per leggere, se avesse opzioni diverse dalla CLI, se nascondesse perché una chiamata è fallita o
se un numero riferito non coincidesse con il file.

### Versione minima da provare

Sola lettura, su dati sintetici: `list_datasets`, `list_tools`/`describe_tool`, `job_history`, `status`, `job_errors`,
`get_results`, più `plan_run` che si limita a stampare il comando `girder-bids` da lanciare a mano. Se non batte
"assistente più `girder-bids --json` nel terminale" sui punti 1 e 2, non vale un plugin.

Nota sul nome: per me non serve un plugin Girder, ma un processo sul mio PC sopra `girder_bids`; lato server solo ciò che
manca (prova a secco, aggregati, marcatura dei job). La scelta spetta alla sezione 2.

## 2. Proposta dell'architetto (2026-12-26)

Legenda: [V] verificato nel codice, [D] dedotto, [C] conoscenza non verificata (core di Girder, specifica MCP, SDK).
Nulla eseguito. Percorsi brevi: `rest.py`, `cohort.py`, `qc.py`, `targets.py` in `bids_hive/girder_bids_hive/`;
`client.py`, `jobs.py`, `history.py`, `errors.py` in `girder-bids-client/girder_bids/`.

### 2.1 Dove vive
**Solo locale (stdio)**, come extra del client (`girder-bids-client[mcp]`, comando `girder-bids mcp`, sullo schema di
`[mount]`); non un plugin Girder, lato server solo le aggiunte di 2.3. Contro il remoto, per ora: `oauth2` è un client
OAuth (`oauth2/girder_oauth/rest.py:54-55`) [V], non un authorization server, e un MCP remoto conforme deve fare da
resource server OAuth 2.1 [C]; il processo web di Girder ospiterebbe sessioni lunghe di un protocollo che evolve [D];
e non cambia il punto principale: i dati arrivano comunque al fornitore del modello.
**Limite da scrivere nella guida:** il server locale è una protezione scelta dal ricercatore, non un controllo
dell'istituto. La chiave API legge tutto ciò che vede l'utente; un assistente con terminale può usare `girder-bids`
direttamente [D]. La chiave va nella configurazione del server MCP, e sui dati clinici l'assistente non deve avere un
terminale con accesso a quella configurazione. Un filtro imposto richiede un modello in istituto o rotte filtrate lato
server (T2).

### 2.2 Inventario
Uno strumento per domanda, nessun passthrough REST, risposte costruite da liste di campi ammessi.
- **Sola lettura:** `list_datasets` (`client.py:512`, `bids_import` `rest.py:349`, `cohort.py:403`), `describe_dataset`
  (`cohort.py:387`, aggregazione nel processo MCP), `find_sessions` (`cohort.py:308`), `list_tools`/`describe_tool`
  (`client.py:423`, `rest.py:2956`), `job_history` (`history.py:7`, `rest.py:2943`; senza `login`, etichette,
  `file_ids`), `job_status` (`client.py:454`, `jobs.py:165`, batch `rest.py:2799`), `job_errors` (`jobs.py:101`, con
  classificazione per causa), `get_results` (`jobs.py:195`, `rest.py:2349`), `summarize_metric` (IQM MRIQC e LST-AI
  dalla coorte `cohort.py:67`; FreeSurfer manca), `qc_progress` (solo conteggi, mai note), `validation_status`.
- **Con conferma:** `plan_run` (non scrive) sopra **`dryRun` di `POST bids_hive/batch/run/:tool`, `rest.py:2591`, già
  usato da `BatchLaunchDialog.js:399`** [V] (la prova a secco esiste; il client non la espone, chiede scope di
  scrittura, non dà stima né `plan_id`); `submit_run(plan_id)` (rifà la prova e rifiuta se le unità sono cambiate);
  `export_table` (`cohort.py:422`, in una cartella configurata); `viewer_link` (`#nifti/compare?items=`).
- **Mai (lo strumento non esiste):** cancel e reset, `force`, `replace`, delete/move/rename, permessi, upload e
  promozione, download e mount, `PUT processing`, impostazioni, worker, manifest, chiavi API, esiti QC, coorti salvate.
  Il server MCP rifiuta di partire con un utente admin.
- **Risorse:** manifest approvati (vista pubblica), guida, provenienza e scheda di un job. Della `dataset_description`
  solo `BIDSVersion`, `DatasetType`, `GeneratedBy`. Niente README, sidecar, TSV grezzi, report HTML, NIfTI.
- **Prompt:** diagnosi di un batch, cosa manca su un dataset, prepara un lancio. Nessun prompt che lanci.

### 2.3 Cosa manca lato server, in ordine
1. **Scope di sola lettura (S).** Confermato: `getTools` (`rest.py:2956`) e `getWidgetSettings` (`rest.py:2967`) sono
   `@access.user` senza scope [V], quindi una chiave limitata è rifiutata [C]; `Hive.tools()` serve a `job()`, a
   `history` e al download. Correzione: `scope=TokenScope.DATA_READ`. Il resto del plugin è già coerente (lettura
   `DATA_READ`, lanci e salvataggi `DATA_WRITE`, admin dove serve) [V]; `GET job/:id`, `user/me`, `resource/lookup` del
   core da verificare [C]. Test: token `core.data.read` + `core.user_info.read` su tutte le letture, 403 sui lanci.
2. **Piano e stima (S/M).** `POST bids_hive/batch/plan/:toolId` con `DATA_READ` sullo stesso codice di `runBatch` con
   `dryRun` forzato. Stima = risorse del manifest (`manifest.py:371`) × unità e durata mediana dei job riusciti; senza
   storico "sconosciuta". Il client espone `plan()`. I tool di dataset fuori da T1.
3. **Stats FreeSurfer nella coorte (M).** Poche colonne (eTIV, ippocampo sx/dx, spessore medio per emisfero, buchi di
   superficie) dallo stato dell'unità come LST-AI; struttura in `hive-worker/hive_worker/freesurfer_stats.py:60` [V],
   chiavi salvate da verificare su un run vero [D].
4. **Audit (S).** Campo `diademaVia` sul job (`_dispatchSessionTool`, `rest.py:2260`), reso da `_job_entry`; l'header
   del client è un'etichetta, la parte affidabile è l'id della chiave API dedicata [C]; in F4 nella provenienza; in
   locale un registro JSONL senza risultati né etichette.

### 2.4 Filtro verso il modello
Profilo predefinito `restricted`: id, tool, parametri, stati, conteggi; aggregati con gruppi sotto 5 soppressi; niente
etichette `sub-`/`ses-`, righe per soggetto, utenti, estratti di log (solo causa classificata), testo libero salvo il
nome del dataset ripulito. Profilo `open` (dati pubblici o sintetici): etichette e righe fino a 50 per risposta, ultime
20 righe di log. Limiti: 100 elementi per lista, 8 kB per risposta. La soglia non impedisce la ricostruzione per
differenza [D]: è riduzione del rischio, non anonimizzazione. `redact` (`errors.py:83-87`) è una regex su `sub|ses` e
lascia passare nomi di file, dataset, date, percorsi, `InstitutionName`, nomi nei log; `run.log()` non è oscurato:
il filtro deve essere per lista ammessa. **DPO/GDPR:** fino a un parere scritto, solo dati sintetici o pubblici; il
profilo si fissa nella configurazione, mai da uno strumento.

### 2.5 Sicurezza
- Prompt injection da log, nomi di file, `dataset_description`, errori dei worker: non restituirli in `restricted`,
  delimitarli come dati, nessuno strumento distruttivo; il danno massimo resta un lancio, che passa da conferma e tetto.
- Conferma con elicitation MCP e riepilogo del server (tool, numero di job, ore stimate, sostituzioni) [C]; senza
  elicitation `submit_run` stampa solo il comando. `readOnlyHint`/`destructiveHint` sono suggerimenti, non protezioni.
- Costi: lanci spenti di default, tetto per piano (20 job) e per giorno nel processo MCP; lato server c'è solo il tetto di
  200 target (`rest.py:378`) e `diadema.launch_users` (`rest.py:499`).
- Chiavi: una di lettura e una con `core.data.write` solo per chi abilita i lanci, token brevi; revoca cancellando la
  chiave, i job già in coda vanno annullati a parte [D].

### 2.6 Tappe (dopo alfa-1)
| Tappa | Contenuto | Taglia | Criterio di uscita |
|---|---|---|---|
| T-1 | scope sulle due rotte e test con chiave limitata | S | il client funziona con una chiave di sola lettura |
| T0a | prototipo locale in sola lettura; `plan_run` stampa il comando | M | sui casi 1-2 il ricercatore lo preferisce a "assistente + `girder-bids --json`", altrimenti ci si ferma |
| T0b | resto della lettura, filtro completo, guida | M | con un dataset sintetico pieno di etichette e istruzioni iniettate, nessuna risposta `restricted` le contiene |
| T1 | rotta `plan`, stima, `diademaVia`, `submit_run` con conferma, `export_table` | M | nessun job parte senza conferma; ogni job riconoscibile nello storico |
| T1b | colonne FreeSurfer in coorte | M | valori uguali ad `aseg.stats` su un run |
| T2 | MCP remoto | L | solo se il DPO o più utenti lo chiedono, con un disegno di sicurezza a parte |

Rischi: SDK e specifica in evoluzione; T1 tocca le rotte di lancio di `rest.py` (alto rischio); la lista ammessa va
tenuta aggiornata. **Paper:** sviluppo futuro, al più una frase fra le prospettive.

### 2.7 Decisioni aperte
1. Si fa? T-1 subito (difetto anche senza MCP), T0a dopo alfa-1 col criterio di abbandono.
2. Locale o remoto? Locale, nel pacchetto del client.
3. Dati: solo sintetici e pubblici fino al parere del DPO (modello esterno su pseudonimi, o modello in istituto).
4. Estratti di log su dati clinici: no in `restricted`.
5. Lanci dall'assistente: sì in T1, spenti di default, con conferma.
6. Soglie (gruppo 5, 20 job per piano, conferma scritta sopra 10): da tarare sulla prova.
7. Colonne FreeSurfer in coorte: da confermare col ricercatore.
8. Storico dei job dei colleghi visibile: no di default.
