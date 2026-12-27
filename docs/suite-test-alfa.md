# Suite di test NeuroGirder su circa cento soggetti (proposta del ricercatore, 2026-12-25)

Fatto solo con letture pubbliche di metadati: nessun dataset scaricato, nessun job lanciato. "Stima" = numero mio, da sostituire con la misura.

## 1. Dataset

**Decisione dell'utente (2026-12-25): dataset principale OpenNeuro ds004199.** B e C restano proposte.

### 1.1 FOMO

- È una raccolta per pre-training self-supervised di fonti pubbliche. Il repo `FOMO-MRI/FOMO60K` oggi risponde come `FOMO-MRI/FOMO50K` (50K scansioni, 15 gruppi: OASIS1/2, BraTS-GEN, MSD, IXI, SOOP, NIMH, DLBS, IDEAS, ARC, MBSR, UCLA, AOMIC, QTAB, NKI). Il data paper v3 descrive FOMO260K (260.927 scansioni) e FOMO45K (RAS, co-registrato, skull-stripped o defacciato).
- Accesso: **gated**. Bisogna accettare i termini con nome ed email: lo può fare solo l'utente.
- Licenza della raccolta: **CC BY-NC-SA 4.0**; ogni dataset conserva la sua; OASIS ha un DUA (niente condivisione a terzi senza permesso scritto, dati su sistemi ad accesso controllato, solo ricerca non commerciale).
  - Server di test interno: ammesso per uso non commerciale con attribuzione; escludere OASIS (PT001, PT002).
  - Paper: citazioni obbligatorie per BraTS-GEN, MSD, IXI, NKI se usati; figure con immagini NC-SA dentro un articolo con altra licenza sono da verificare (meglio prendere le figure da dati CC0).
- Formato: NIfTI **non BIDS**: `PT009_IDEAS/sub_10010/ses_1/{t1,flair}.nii.gz`, senza sidecar JSON (metadati in `mri_info.tsv`), DWI ridotte a volumi 3D senza bval/bvec, ID rinumerati. Tutto riorientato in RAS, 4D ridotte a 3D, serie con meno di 15 fette scartate.
- Dimensioni: repo ~1,46 TB; per soggetto, due esempi letti: IDEAS 17 MB (T1+FLAIR), SOOP 139 MB (T1, FLAIR, 2 DWI). 100 soggetti: 2-14 GB.
- Estrarre 100 soggetti (dopo l'accettazione): `huggingface_hub.snapshot_download("FOMO-MRI/FOMO50K", repo_type="dataset", allow_patterns=[f"PT009_IDEAS/{s}/*" for s in scelti])`.
- Idoneità: **no come dataset principale**. Non è BIDS (servirebbe un nostro convertitore, e proveremmo quello); non è "grezzo" per MRIQC; parte dei gruppi è skull-stripped in FOMO45K (nel 50K/260K verificare file per file), quindi recon-all e LST-AI non sono garantiti; nessuna lesione da SM. Utile come **prova negativa** di import (20 soggetti non BIDS: il validator deve dirlo chiaramente).

Fonti: https://huggingface.co/datasets/FOMO-MRI/FOMO50K , https://arxiv.org/abs/2506.14432 , https://fomo25.github.io/

### 1.2 Alternative (tutte già in BIDS o quasi)

| Dataset | Licenza | Contenuto | Dimensione | A cosa serve |
|---|---|---|---|---|
| OpenNeuro **ds004199** (Bonn FCD) | CC0 | 170 soggetti (85 epilessia FCD II, 85 controlli), 170 T1w + 170 FLAIR (contati), BIDS con JSON e participants.tsv, maschere FLAIR `_roi` | 4,1 GB; 100 sogg. ~2,4 GB | **A, principale**: import, MRIQC, recon-all, batch, coorte, viewer |
| OpenNeuro **ds004173** (MR-ART) | CC0 | 148 adulti sani, 3 T1w ciascuno (fermo, poco e molto movimento), defacciati con PyDeface, **punteggi 1-3 di neuroradiologi** (`derivatives/scores.tsv`), report MRIQC inclusi | 4,5 GB; 30 sogg. ~1 GB | **B, QC**: verità di riferimento per QC e IQM |
| SM Lubiana (open_ms_data) | CC BY (dal README del mirror; verificare sul sito d'origine) | 30 pazienti SM con maschere di consenso | piccolo | **C, LST-AI** |
| SM Mendeley 10.17632/8bctsm8jz7.1 | CC BY 4.0 | 60 pazienti SM, T1/T2/FLAIR, maschere di consenso, non BIDS; fette spesse (a memoria, verificare) | 0,75 GB zip | C, alternativa |
| OpenNeuro ds005602 (IDEAS) | CC0 | 542 cartelle, T1+FLAIR; niente participants.tsv nella radice | 4,1 GB | riserva per scala |
| FOMO50K/45K | CC BY-NC-SA + DUA | vedi 1.1 | 2-14 GB per 100 | prova negativa |

Proposta: **A = 100 soggetti di ds004199 (50 FCD + 50 controlli), B = 30 soggetti MR-ART (90 T1w), C = 10 pazienti SM convertiti in BIDS**. Due dataset CC0 bastano per il paper e si possono ridistribuire e mostrare nelle figure.

Da verificare prima: defacing di ds004199 (non dichiarato nei file letti; sta nel data paper); i suoi JSON portano nome e indirizzo dell'istituto, seriale e orario (dati pubblici CC0, ma utili per la prova sui log). Le FCD non sono lesioni da SM: LST-AI su A è solo prova funzionale.

Fonti: https://openneuro.org/datasets/ds004199 , https://openneuro.org/datasets/ds004173 , https://openneuro.org/datasets/ds005602 , https://github.com/muschellij2/open_ms_data , https://data.mendeley.com/datasets/8bctsm8jz7/1

Selezione per A (soggetti fissati e versionati, seme fisso): scaricare da `https://s3.amazonaws.com/openneuro.org/ds004199/`, snapshot 1.0.6; filtrare participants.tsv ai 100 scelti; annotare checksum.

## 2. Suite

Chi: **A** automatica (script), **R** ricercatore, **M** admin. Ogni prova salva una riga in un CSV (prova, data, commit, digest immagini, esito, tempo).

### L0. Infrastruttura (prima su minikube, poi cluster)

| ID | Scopo e passi | Riesce se | Misure | Chi |
|---|---|---|---|---|
| I1 | DNS e rete: controlli 1-3 di `docs/deploy-test.md` §3 | nomi risolti; da IP diverso 443 e 53 chiusi; scansione porte: solo 443 e 53 | porte aperte | M, R |
| I2 | TLS: curl e girder_bids con la CA; senza CA | con CA 200; senza CA errore di certificato; nessun `verify=False` | | A |
| I3 | Keycloak: login web, token client, logout, utente disabilitato | 4/4; disabilitato non rientra | tempo di login | R, M |
| I4 | Harbor: tutte le immagini per digest, nessun tag `latest` | nessun pull da registry esterni | dimensioni, tempo di pull a freddo | A |
| I5 | NetworkPolicy: da un pod worker tentare Mongo, RabbitMQ, Redis | tutte le connessioni rifiutate (il CNI le applica) | | A |
| I6 | Riavvio di tutti i pod e di un nodo | dati presenti, login ok, dnsmasq non blocca la ripartenza | tempo di ripristino | M |

### L1. Import e validazione

| ID | Passi | Riesce se | Misure | Chi |
|---|---|---|---|---|
| D1 | Upload di A con girder_bids da PC del ricercatore | numero di file e checksum identici al locale | GB, minuti, MB/s | A |
| D2 | Validator automatico su A e B | stessi codici di errore/avviso del `bids-validator` locale alla stessa versione; `.bidsignore` rispettato (`_roi`) | durata, RAM di picco | A |
| D3 | Indicizzazione: soggetti, sessioni, participants | 100/100 soggetti, colonne e valori uguali al TSV | secondi | A |
| D4 | Upload interrotto a metà (kill del client) e ripreso | nessun duplicato, stato finale come D1 | secondi ripresi | A |
| D5 | Difetti seminati in una copia di 5 soggetti (manca dataset_description, nome errato, gzip troncato, JSON rotto) | ogni difetto segnalato con il file; avviso saltabile, nessun 500 | difetti trovati/4 | A |
| D6 | 20 soggetti FOMO così come sono | il messaggio dice che non è BIDS e perché | | R |
| D7 | Caricamento dal browser di 5 soggetti | completo, avanzamento visibile | clic, tempo | R |

### L2. Calcolo

MRIQC accetta T1w, T2w, bold, dwi: **non FLAIR**. "MRIQC su tutti" = le T1w (`modality=["T1w"]`).

| ID | Passi | Riesce se | Misure | Chi |
|---|---|---|---|---|
| C1 | Un job per tool (MRIQC, recon-all, LST-AI) su una sessione | successo, log completo, risultati nel viewer | tempo, RAM e CPU di picco, GB prodotti | R |
| C2 | Batch MRIQC sulle 100 T1w di A e le 90 di B (tetto 200 per richiesta) | ≥98% successo; ogni fallimento ha causa leggibile; nessun job resta RUNNING/QUEUED | job/ora, attesa in coda, cause | A |
| C3 | recon-all su **1 soggetto** (esperimento che ne mostra il funzionamento: decisione del 2026-12-25; più soggetti si valutano al deploy vero), LST-AI su 10 SM + 5 di A | recon-all completato e risultati nel viewer; 100% LST-AI sugli SM | ore, RAM di picco, disco | A, R |
| C4 | Rilancio dello stesso batch; variante con parametri diversi; stesso nome variante con parametri diversi | completati saltati; variante separata; rifiuto con messaggio dei parametri diversi | | A |
| C5 | Scalabilità: worker **pull** con KEDA, 1, 2, 4 pod sugli stessi 20 soggetti | throughput a 4 ≥ 3 volte quello a 1; si torna a 0 pod a coda vuota | job/ora, avvio pod | M, A |
| C6 | Uccidere il pod worker durante un job | entro la scadenza del lease il job è chiuso o rimesso in coda, mai appeso; nessun derivato a metà | minuti al recupero | A |
| C7 | Staccare la rete a un worker pull; poi riattaccarla | il job passa a errore o a un altro worker; il vecchio non riesce più a scrivere | | M |
| C8 | Riavviare il pod di Girder a batch in corso | 0 job persi o doppi | | A |
| C9 | Annullare 1 job e un intero batch | stato annullato entro 60 s (soglia proposta), processo del tool terminato, niente derivati | secondi | A, R |
| C10 | Disco assetstore quasi pieno (PVC piccolo su minikube) | rifiuto con messaggio chiaro, dati intatti | | M |
| C11 | **Equivalenza con la CLI**: stessa immagine per digest, stessa riga di comando, stessa CPU; MRIQC su 10, recon-all su 1 (vedi C3), LST-AI su 5. Prima si misura CLI contro CLI (due corse) | piattaforma vs CLI non peggio di CLI vs CLI. Se la CLI è deterministica: IQM identici (tolleranza relativa 1e-6), volumi aseg/aparc identici, Dice 1. Altrimenti soglie dichiarate prima: volumi entro 1%, Dice ≥0,99 | tabella di differenze, Bland-Altman | R |

### L3. Conformità BIDS dei derivati

| ID | Passi | Riesce se | Chi |
|---|---|---|---|
| B1 | Scaricare ogni `derivatives/<tool>-<variante>/` e passarlo a bids-validator | 0 errori; avvisi elencati e motivati | A |
| B2 | dataset_description: `DatasetType`, `GeneratedBy` (versione), `DatasetLinks`/`SourceDatasets` | presenti; la radice citata è il **dataset più vicino** | A |
| B3 | 20 file a caso: risalire a job, input, versione, parametri e rilanciare a mano | 20/20 | R |
| B4 | Tentare un lancio su una sessione dentro `derivatives/` | rifiutato (interfaccia e client) | A |
| B5 | Albero scaricato confrontato con quello prodotto in locale | stessi nomi, differenze elencate; i miei script leggono senza modifiche | R |

### L4. Coorte, viewer, QC, client

| ID | Passi | Riesce se | Misure | Chi |
|---|---|---|---|---|
| V1 | Coorte: filtri per gruppo, modalità, IQM; export | conteggi uguali a quelli calcolati dai file scaricati; CSV unibile a participants.tsv | secondi per ricerca (< 5 s proposto) | R |
| V2 | Aprire 20 sessioni nel viewer; 2 e 4 pannelli; etichette aparc+aseg; superfici; maschera LST-AI su FLAIR | orientamento e allineamento uguali a freeview/FSLeyes sugli stessi file, L/R compreso | secondi al primo rendering, errori console | R |
| Q1 | QC (alpha): 2-3 valutatori in cieca sulle 90 T1w di B | completato senza perdite di giudizi; esportato in `derivatives/qc` | kappa/AC1 fra valutatori e contro i punteggi MR-ART, secondi/caso | R |
| Q2 | IQM di MRIQC su B contro i punteggi dei neuroradiologi e contro i report inclusi nel dataset | stessa direzione attesa; AUC riportata (non è un criterio sul software; il defacing altera le metriche sullo sfondo) | AUC | R |
| P1 | girder_bids: connetti, lancia, aspetta, `download_derivatives` | notebook va dall'inizio alla fine senza toccare il web | righe di codice, tempo morto di polling | R |
| P2 | Mount FUSE in sola lettura e script di analisi sopra | stessi risultati che sui file locali; scrittura rifiutata; `.nii.gz` aperti | MB scaricati, tempo | R |

### L5. Permessi e sicurezza

Utenti: proprietario, lettore, scrittore, estraneo, admin.

| ID | Passi | Riesce se | Chi |
|---|---|---|---|
| S1 | Matrice utente x operazione (vedere, scaricare, lanciare, annullare, coorte, QC, mount) via REST con id diretti | 100% come atteso; l'estraneo non vede né conta nulla | A |
| S2 | Revoca a sessione aperta e a job in coda | al più tardi alla richiesta successiva: negato | A |
| S3 | Token di un job usato su un'altra cartella, dopo la fine, dopo l'annullamento | sempre rifiutato | A |
| S4 | Worker con segreto errato; URL http pubblico; upload con `../` nel nome | rifiutati | A |
| S5 | grep nei log di tutti i pod (label `sub-`, percorsi, token, InstitutionName) | nessun token; `sub-`/`ses-` solo nel log del job | A |
| S6 | Scansione immagini in Harbor (Trivy) e segreti nelle immagini | nessun segreto; CVE critiche elencate | M |

### L6. Usabilità (per il paper)

3-5 ricercatori o clinici che non hanno sviluppato la piattaforma; 30-45 minuti ciascuno, senza aiuto.
Compiti: caricare 3 soggetti e leggere la validazione; lanciare MRIQC; capire un job fallito (seminato); trovare cosa ha già fatto un collega; aprire una segmentazione e dire se è buona; scaricare i derivati e aprirli.
Misure: riuscita per compito (soglia proposta ≥80%), tempo, errori, richieste d'aiuto, SUS (riferimento usuale 68), gli stessi compiti da CLI per chi la usa. Registrare solo un codice partecipante; chiedere al PI se serve un parere etico.

### L7. Misure per il paper

- End-to-end per soggetto: upload, attesa, calcolo, ritorno risultati, download; **overhead della piattaforma** = totale meno tempo del tool (da C11).
- Throughput e risorse per 1/2/4 worker (C5); GB di input e derivati per soggetto e per tool.
- Affidabilità: job lanciati, falliti per causa, recuperati (C2, C3, C6-C9).
- Equivalenza (C11), ricostruzione della provenienza (B3), QC (Q1), SUS.
- Confronto con XNAT, LORIS, brainlife.io, CBRAIN (tabella 2 della bozza): criteri fissati prima, ogni cella con fonte e data; "provato" distinto da "dichiarato". Gli stessi compiti di L6 installando almeno XNAT è il solo confronto misurato; il resto resta qualitativo.

Nota per la bozza: la frase "tens of sessions" e la riga "Proven at thousands of sessions" vanno aggiornate con i numeri veri; dati pubblici su NeuroGirder non sostituiscono la prova su DIADEMA.

## 3. Cosa serve prima

- **Immagini**: MRIQC e validator pronte in sviluppo; l'immagine del worker FreeSurfer 8.1.0 non è sul PC di sviluppo e il componente k8s FreeSurfer e LST-AI è segnato NON PROVATO. LST-AI ~19 GB, FreeSurfer decine di GB. Manifest con Test + Approve per FreeSurfer e LST-AI.
- **Licenza FreeSurfer** come Secret.
- **Scalare**: un worker push registrato = un job alla volta. Per C2/C5 servono i worker pull con KEDA (`deploy/remote-worker/k8s/scaledjob.yaml`, `maxReplicaCount: 3`: portarlo a 4); in `deploy/k8s/components` ci sono Deployment a 1 replica.
- **CPU/RAM**: i componenti limitano a 4 CPU e 16 GiB per worker (LST-AI dichiara 8 CPU nel manifest: i tempi saranno più lunghi). Per 4 worker in parallelo: almeno 16 core e 64 GiB. Il PC di sviluppo (16 core, 30 GiB) regge un worker per volta.
- **GPU**: non indispensabile. LST-AI gira su CPU (`device=cpu`, timeout 4 h). Per la GPU servono device plugin NVIDIA e risorsa nel manifest k8s, che oggi non c'è.
- **Disco (stime)**: input A+B+C ~5 GB (assetstore); MRIQC ~190 immagini 2-5 GB; recon-all 0,3-1 GB per soggetto (30 soggetti: 10-30 GB); LST-AI < 1 GB. Assetstore: i 50 GiB di `storage.yaml` bastano per la suite, non per recon-all su tutti i 100 (portare a 150 GiB). PVC soggetti FreeSurfer 20 GiB con `FREESURFER_KEEP_DAYS=2`: 40-50 GiB. Mongo 5 GiB ok. Harbor: almeno 100 GiB. Effimero worker come da componenti (15-30 GiB). Più il disco locale per la CLI di confronto (~20 GB).
- **Tempi (stime)**: MRIQC T1w 10-20 min (manifest: 5-30): 190 immagini ~48 h con 1 worker, ~12 h con 4. recon-all 3-8 h per soggetto: 10 soggetti 30-80 ore-worker. LST-AI CPU: ignoto sui dati veri (100-140 s sui sintetici).

## 4. Ordine

1. Scelta dataset e script di selezione; D1-D3 e un job per tool **in locale/minikube** (C1).
2. Cluster: L0.
3. L1 completa.
4. C2 (MRIQC, notte), C4, C6, C8, C9.
5. C3 (recon-all su 1 soggetto, una notte), C11.
6. L3, V1-V2, P1-P2, L5.
7. C5, Q1-Q2.
8. L6, poi raccolta L7.

### Versione minima: un giorno

Presupposto: cluster e immagini già pronti e provati su minikube (altrimenti il giorno va in quello).

| Quando | Cosa |
|---|---|
| mattina, 1 h | I1, I2, I3, I5 |
| mattina | D1-D3 con **20 soggetti** di ds004199 (~500 MB), D5 |
| tarda mattina | C1: MRIQC e LST-AI su 1 soggetto; recon-all su 1 lanciato subito (finisce la sera) |
| pomeriggio | batch MRIQC sui 20; C6 (pod ucciso) e C9 (annulla) durante il batch |
| pomeriggio | B1, B2, P1, V2; S1 ridotta (proprietario, lettore, estraneo), S3, S5 |
| notte | MRIQC sui 100 |
| giorno dopo, 1 h | conteggio esiti, C11 su 3 soggetti MRIQC |

Uscita dal minimo: si va avanti solo se nessun job resta appeso, nessun accesso indebito, checksum identici, derivati validi.

Non coperto: test run #58 (non ancora implementato), federazione, DICOM, defacing in ingresso, migliaia di sessioni.

## Limitazioni da dichiarare nel paper

Decise dall'utente (2026-12-26); nel testo senza dettagli tecnici dell'infrastruttura.

- **Una sola infrastruttura.** Tutte le prove sono state fatte su un solo cluster: tempi e scalabilità possono
  dipendere da quell'architettura.
- **Storage non ottimale per lo scaling.** Lo spazio disco dei nodi (immagini dei container, dati temporanei dei
  job) e la memoria per job non erano dimensionati per i tool pesanti: le immagini molto grandi (FreeSurfer)
  entravano su pochi nodi e i picchi di memoria limitavano i job in parallelo, per cui spesso non si è potuto
  scalare quanto le risorse di calcolo avrebbero permesso. I numeri di scalabilità sono quindi un limite inferiore
  per questa configurazione, non il massimo della piattaforma.
