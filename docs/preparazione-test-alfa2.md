# Preparazione ed esecuzione dei test su alfa-2 (cluster)

Suite: `docs/suite-test-alfa.md`; esiti e misure: `docs/registro-test-alfa.md` (qui non si ripetono). Commit delle prove:
alfa-2 (`dda3fd0`) con il fix del deploy `6552332`. S1-S6: `deploy/k8s/jobs/s-common/README.md`
(istanza di prova). Esclusa la federazione. Ogni cartella di `deploy/k8s/jobs/` ha il suo README.

## Regole

- Le prove del paper si rifanno tutte su alfa-2: quelle fatte su alfa-1 sono servite a trovare i bug e **non contano**.
- Per non toccare i derivati di alfa-1 (che farebbero saltare o rifiutare i lanci), D1 carica una **seconda copia**,
  `OpenNeuro/ds004199-a2`, e tutti gli script usano quella.
- Un solo test pesante alla volta. Prima di ognuno: nessun pod di worker attivo e nessun job in coda, disco dell'assetstore.
- Nessuna immagine nuova, nessun PVC nuovo o ingrandito.

## Risorse

| Voce | Requisito |
|---|---|
| Assetstore | spazio per almeno 20 GB (dataset e derivati) oltre a quello già usato |
| ds004199 | 4,15 GB, 771 file |
| Derivati attesi | C2 ~8,4 GB; C1 0,06; C3 (1 soggetto) 0,3-1; C4, C5, C6-C9 meno di 5 |
| Disco dei nodi | spazio per le immagini dei tool (FreeSurfer e LST-AI ~20 GB ciascuna) |

## Come si lancia

```bash
export KUBECONFIG=~/.kube/<cluster>.yml; J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> <script.py>                # Job client-<nome>, come il ricercatore del Secret
ARGS="n=20 variant=x" $J/client-run/run.sh <ctx> $J/batch/batch_run.py
kubectl --context <ctx> -n neurogirder logs -f job/client-<nome>
kubectl --context <ctx> -n neurogirder delete job/client-<nome> configmap/client-<nome>   # prima di rilanciarlo
```

Serve il Secret `openneuro-uploader` (chiave API del ricercatore, creato dall'utente; c'è già). Gli script non sono
pensati per dati clinici: alcuni stampano percorsi con etichette `sub-` di dati pubblici.

## Test per test

Stato: **mai** = mai fatto; **rifare** = fatto solo su alfa-1 o su minikube. "A" = lo fa l'agente, "U" = serve l'utente.
Durate stimate, da sostituire con le misure del registro.

### L0 e L1

| ID | Stato | Prerequisiti | Lancio | Misura | Durata | Chi | Rischio |
|---|---|---|---|---|---|---|---|
| I1 | mai | accesso da un IP non ammesso e da uno ammesso | scansione delle porte dall'esterno; dnsmasq non è installato, quindi niente porta 53 | porte aperte | 15 min | U | nullo |
| I2 | rifare | - | `jobs/infra-checks/run.sh` | TLS con e senza CA | 1 min | A (fatto); da PC con `girder_bids`: U | nullo |
| I3 | rifare | utenti di prova in Keycloak | dal browser: login, token del client, logout, utente disabilitato | 4/4, tempo di login | 20 min | U | nullo |
| I4 | rifare | - | `jobs/infra-checks/run.sh` | registro, digest, `latest`, dimensioni | 1 min | A (fatto); il pull a freddo richiede un nodo vuoto | nullo |
| I5 | rifare | - | `jobs/infra-checks/run.sh` | connessioni rifiutate | 1 min | A (fatto) | nullo |
| I6 pod | mai | nessun job né upload | `kubectl rollout restart` di Deployment e StatefulSet, poi D1 verifica | tempo di ripristino, dati presenti | 15 min | A | servizio giù per pochi minuti |
| I6 nodo | mai | finestra concordata | drain e riavvio di un nodo | idem | 30 min | U | volumi RWO da riagganciare |
| D1 | rifare | Secret, collection `OpenNeuro` | `DATASET_NAME=ds004199-a2 jobs/openneuro-import/run.sh`, poi `DATASET_NAME=ds004199-a2 jobs/d1-verify/run.sh` | file, byte, MB/s, checksum | 1-2 h (il download da OpenNeuro non conta) | A | 4 GB di disco |
| D2 | rifare | D1; validator approvato | `jobs/d-upload/d3_index.py` (stato della validazione); confronto col validatore locale sulla stessa versione | codici, durata, RAM | 10 min | A; confronto locale: U/agente sul PC | nullo |
| D3 | rifare | D1 | `jobs/d-upload/d3_index.py` | soggetti, colonne, conteggi | 1 min | A | nullo |
| D4 | mai | D1 | `jobs/d-upload/d4_resume.py` (cartella privata, cancellata alla fine) | doppioni, identità, secondi | 5 min | A | basso |
| D5 | mai | D1; validator | `jobs/d-upload/d5_defects.py` (staging mai pubblicato, cancellato) | difetti trovati/4 | 10 min | A | basso |
| D6 | mai | accettare i termini di FOMO | upload di 20 soggetti così come sono | chiarezza del messaggio | 30 min | U | - |
| D7 | mai | browser | upload di 5 soggetti dalla pagina | clic, tempo | 15 min | U | basso |

### L2

| ID | Stato | Prerequisiti | Lancio | Misura | Durata | Chi | Rischio |
|---|---|---|---|---|---|---|---|
| C1 MRIQC | rifare | D1; manifest approvato | `client-run/c1_mriqc.py` | tempo, RAM, file | 20 min | A | basso |
| C1/C3 recon-all | rifare | D1; licenza; manifest v5 | `ARGS="tool=freesurfer n=1 variant=c3" client-run/run.sh batch/batch_run.py` con `DEADLINE=50000` | ore, RAM di picco, GB | 2-5 h | A | OOM; un pod solo, su un nodo con l'immagine FreeSurfer |
| C1/C3 LST-AI | mai | vedi "LST-AI" sotto | `batch_run.py` con `tool=lstai n=1`, poi `n=10` (parametri di `lstai` da aggiungere in `PARAMS`) | tempo, RAM e CPU di picco, GB, OOM | ignota su dati veri (100-140 s sui sintetici) | U prepara e approva, A lancia | un pod da 8 CPU e 16 GiB alla volta |
| mriqc-group | mai | manifest v3 **non approvato** (Test e Approve in Workers) | `h.mriqc_group.run(dataset)` dopo C2 | tempo | 10 min | U approva, A lancia | basso |
| C2 | rifare | D1; nessun altro job | `ARGS="variant=c2all" DEADLINE=30000 client-run/run.sh batch/batch_run.py` | job/h, attese, fallimenti (≥98%) | 2-2,5 h; solo T1w di A (le 90 di B con Q2) | A | carico sui nodi MRIQC, disco 8 GB |
| C4 | mai | C2 | `checks/c4_rerun.py` | saltati, separati, rifiutati | 20 min | A | basso |
| C5 | rifare | nessun altro job | `kubectl patch scaledjob mriqc-pull` con `maxReplicaCount` 1, 2, 4, e ogni volta `ARGS="n=20"` + `batch_run.py`; poi rimettere 21 | throughput 1/2/4, ritorno a 0 pod | ~3,5 h + 1,8 + 1 | A | modifica temporanea allo ScaledJob |
| C6 | mai | `batch_run.py` con `n=4` in corso | `batch/fault.sh <ctx> c6` | minuti al recupero, derivati a metà | 25 min | A | un job perso se il recupero non va |
| C7 | mai | idem | `batch/fault.sh <ctx> c7` (rete tolta 8 min) | chi scrive dopo il ritorno | 30 min | A | idem |
| C8 | mai | idem con `n=8` | `batch/fault.sh <ctx> c8` | job persi o doppi | 25 min | A | interfaccia giù per 1-2 min |
| C9 | mai | nessun altro job | `batch/batch_cancel.py` | secondi (< 60), niente derivati | 10 min | A | basso |
| C10 | mai | PVC piccolo | **non sul cluster** | - | - | U | disco pieno ferma tutto |
| C11 | rifare | C2 (variante `c2all`); **soglie approvate** | `NODES=... c11-cli/run.sh` (3 corse per soggetto), poi `c11-cli/compare_n.py` | vedi sotto | 30-40 min | U approva, A lancia | 30 pod; CPU diversa dalla piattaforma |

### L3, L4, L6, L7

| ID | Stato | Prerequisiti | Lancio | Misura | Durata | Chi |
|---|---|---|---|---|---|---|
| B1, B2 | rifare | C2 | `VARIANTS=c2all jobs/b1-validate/run.sh` | errori, avvisi, campi | 30 min | A |
| B3 | mai | C2 | `checks/b3_provenance.py` | 20/20 file risalibili; il rilancio a mano è del ricercatore | 5 min | A, poi U |
| B4 | mai | C2 | `checks/b4_refused.py` | rifiuto 400 | 1 min | A |
| B5 | mai | C11 | confronto dell'albero di C11 (CLI) con quello scaricato; gli script del ricercatore | differenze di nomi | 30 min | U |
| V1 | mai (su alfa-2) | C2 | `checks/v1_cohort.py` | conteggi, secondi | 5 min | A; filtri per gruppo dal web: U |
| V2 | mai | sessioni con derivati, browser | 20 sessioni nel viewer, confronto con freeview | orientamento, secondi | 1-2 h | U |
| Q1 | mai | import di MR-ART, 2-3 valutatori | pagina QC (alpha) | kappa/AC1 | ore | U |
| Q2 | mai | `DATASET=ds004173 SUBJECTS=30 jobs/openneuro-import/run.sh` (~1 GB), MRIQC sulle 90 T1w, export della coorte, `derivatives/scores.tsv` | `checks/q2_auc.py cohort.csv scores.tsv` | AUC | 1,5 h | A |
| P1 | mai | D1 | `checks/p1_notebook.py` | righe, tempo | 20 min | A |
| P2 | mai | PC con FUSE | `h.mount(...)` e gli script di analisi | MB, tempo, scrittura rifiutata | 30 min | U |
| L6 | mai | 3-5 partecipanti, parere etico (PI) | compiti della suite | riuscita, SUS | giorni | U |
| L7 | - | C2, C3, C5-C9, C11, B3 | raccolta dal registro | - | - | A |

## LST-AI su dati non sintetici (decisione dell'utente, 2026-12-27)

`ds004199-a2`: 170 soggetti senza sessioni, **170 con esattamente una T1w e una FLAIR**. Sono pazienti con FCD e
controlli, non SM: la prova misura funzionamento e risorse, non l'accuratezza sulle lesioni.

L'immagine `lstai-worker:1.2.0` di alfa-2 è già in Harbor (build di `dda3fd0`, digest in `registro-deploy-k8s.md`): non
serve costruirla. L'overlay del cluster include ora `components/lstai-keda` in pausa, **non ancora applicato**.

Serve dall'utente, in quest'ordine:

1. Un nodo dedicato a LST-AI (8 CPU, 16 GiB, ~20 GB di disco per l'immagine), con etichetta e taint
   `neurogirder.io/tool=lstai`:
   `kubectl label node <nodo> neurogirder.io/tool=lstai --overwrite`, poi il taint `NoSchedule` (togliendo quello di
   un altro tool, se c'è).
2. La chiave `LSTAI_PULL_SECRET` (valore nuovo, casuale) nel file dei segreti dell'overlay. Cambia il nome del Secret:
   l'`apply` riavvia tutto ciò che lo usa, MongoDB compreso (~8 min), quindi solo senza job in coda.
3. In *Admin → Workers*: registrare il worker pull `lstai-pull`, tool `lstai`, con quel secret.
4. Dopo il primo pod avviato a mano (lo fa l'agente, serve a mostrare il manifest v3): **Test** e **Approve** di `lstai`.
5. Ok a togliere la pausa nell'overlay.

Sottoinsieme proposto: **C1 su 1 soggetto, poi C3 sui primi 10** (gli stessi di C11), un pod alla volta. La durata del
primo soggetto decide se 10 stanno in una notte.

## C11: soglie proposte (da approvare dall'utente; #69)

MRIQC non è deterministico, quindi la piattaforma si confronta con la dispersione della CLI. **3 corse CLI** per
soggetto, 10 soggetti, 68 IQM, e la corsa della piattaforma (`mriqc-c2all`). Ogni corsa si giudica contro altre tre:
è "fuori" se dista dalla loro mediana più di quanto ne distino loro.

| Soglia | Valore proposto, **da approvare** |
|---|---|
| Differenza relativa sempre tollerata | 1% (1e-2) |
| La piattaforma passa se la sua quota di valori "fuori" non supera quella della peggiore corsa CLI di più di | 5 punti |
| IQM da spiegare a parte | fuori per la piattaforma in almeno 5 soggetti su 10 e mai per la CLI |
| Disposizione | dichiarata prima della corsa; nessun IQM escluso dopo |

`--random-seed` di MRIQC non è fra i parametri del manifest: provarlo vuol dire cambiare il manifest e riapprovarlo
(decisione dell'utente). Per recon-all e LST-AI le soglie della suite restano volumi entro 1% e Dice ≥0,99, anche
queste **da approvare**; il confronto CLI di recon-all e LST-AI non è ancora scritto.

## Ordine di una sessione

L0 (I2, I4, I5) → D1, verifica, D2-D3 → D4, D5 → C1, P1 → C2 → C4, B1-B4, V1 → C9, C6, C7, C8 → C5 → C3 → Q2 → I6
(pod) → C11 (dopo l'ok). Con l'utente: I1, I3, I6 nodo, C10, D6, D7, V2, Q1, P2, B5, LST-AI, mriqc-group, L6.

**Versione minima (un giorno):** I2, I4, I5; D1, D3, D5; C1; C2; C6 e C9; B1-B4; V1; P1; recon-all su 1 di notte.

## Serve dall'utente

1. Approvare le soglie di C11.
2. Test e Approve di `mriqc-group`; le cinque azioni per LST-AI (sezione "LST-AI").
3. Prove da browser e da PC: I1, I3, D7, V2, Q1, P2.
4. Finestra per il riavvio di un nodo (I6) e decisione su C10.
5. D6: accettare i termini di FOMO, o saltarlo.
