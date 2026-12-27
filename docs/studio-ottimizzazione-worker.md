# Studio di ottimizzazione dei worker sul cluster (alfa-1)

Avviato il 2026-12-26 su richiesta dell'utente; **se entri nel paper si decide dopo** (al più come paragrafo dei
risultati di C5 o come materiale supplementare). Domanda: con le risorse di un cluster fisso, quale dimensione dei
pod dei worker dà più soggetti all'ora senza fallimenti, per MRIQC e per FreeSurfer.

Le misure e gli esiti di ogni prova vanno anche in `registro-test-alfa.md`; qui il disegno, le configurazioni e le
conclusioni. Ambiente: tag `alfa-1`, cluster RKE2 su OpenStack con 5 worker da 16 vCPU e ~55 GiB (vedi il
registro). Dataset: ds004199.

## Metodo

- **Lancio**: client `girder_bids` in un Job nel cluster (`deploy/k8s/jobs/client-run/`), come ricercatore, batch
  sui primi N soggetti in ordine di etichetta (stesso insieme a ogni prova), una variante di derivati per prova.
- **Pod**: un pod per job in coda (KEDA ScaledJob, modo pull), sparsi sui nodi con `topologySpreadConstraints`;
  immagine già presente su tutti i nodi (scaricata prima con un DaemonSet provvisorio), così l'avvio non dipende
  dal registry.
- **Misure**: tempo totale del batch e per job (dal client), soggetti all'ora; per pod, da Prometheus con
  `deploy/k8s/tools/pod_metrics.py`: CPU media sulla vita del pod e massima, throttling CFS, memoria di lavoro
  massima, nodo; riservato e usato per nodo (`kubectl describe node`, `kubectl top node`). Fallimenti e causa.
- **Confronto**: una configurazione alla volta, mai cambiata a batch in corso (i pod nuovi la prenderebbero e il
  batch le mescolerebbe).
- **Limite**: un solo cluster e una sola corsa per configurazione (per ora); va scritto fra i limiti.
- **Limite**: storage dei nodi non dimensionato per lo scaling (disco immagini da ~52 GB, FreeSurfer ~41 GB su
  containerd, picchi di memoria): spesso non si è scalato quanto CPU e memoria libere avrebbero permesso. Nel paper
  fra le limitazioni (`docs/suite-test-alfa.md`, ultima sezione).

## MRIQC

| Config | Pod (richiesta / limite) | Parametri MRIQC | Pod max | Per nodo | Prova |
|---|---|---|---|---|---|
| 0 | 2 CPU, 16 GiB (= limite) | `nprocs=1`, `mem_gb=6` | 4 | - | C1 (1 soggetto) |
| A | 4 CPU, 16 GiB (= limite) | `nprocs=4`, `omp_nthreads=4`, `mem_gb=12` | 15 | 3 | C5-A, 20 soggetti (`c2_mriqc_batch.py`) |
| B | 2 / 4 CPU, 12 / 16 GiB | come A | 20 | 4 | C5-B, 20 soggetti (`c5b_mriqc_batch.py`) |

Poi C2 su tutti i soggetti (`c2all_mriqc_batch.py`) con la configurazione migliore.

**Prime osservazioni** (da completare a fine prova):

- Config 0: CPU media 0,88 core su 2 (`nprocs=1` usa un core), memoria massima 8,55 GiB, 1033 s dal lancio alla fine.
- **Config A, risultato (C5-A)**: 20/20 riusciti, batch 1327 s dal lancio alla fine (~54 soggetti/ora), 15 pod in
  parallelo e poi 5. Per pod (20): vita mediana 630 s (360-690), CPU media mediana 1,51 core su 4 (massimo 3,8,
  throttling fino al 10%), memoria massima mediana 4,6 GiB, massimo 11,6 GiB (5 pod su 20 oltre 8 GiB: 8,1-11,6). Rispetto alla
  config 0 il singolo soggetto passa da ~950 s a ~630 s di MRIQC con 4 CPU invece di 1 usata: 1,5 volte più veloce,
  non 4. Distribuzione: 3-6 pod per nodo nell'arco del batch (i 5 della seconda ondata vanno dove si libera posto).
- **Config B, risultato (C5-B)**: 20/20 riusciti, batch **786 s (~92 soggetti/ora, 1,7 volte A)**, 20 pod insieme,
  4 per nodo. Per pod: vita mediana 600 s (390-660, come A: le CPU prenotate in meno non rallentano il singolo
  soggetto), CPU media mediana 1,58 core, throttling ≤ 10%, memoria massima mediana 4,6 GiB e massimo 7,1 GiB, 0 OOM.
  I picchi più bassi di A sugli stessi soggetti non sono spiegati (una corsa per configurazione). **Scelta per C2 su
  tutti i soggetti: B.**
- Config A, primi 8 minuti con 15 pod: CPU media 1,18 core per pod su 4 (massimo 3,6, throttling fino al 16% nei
  picchi), memoria massima 11,6 GiB. Nodi riservati al 77-95% (CPU) e 87-95% (memoria), usati al 32-62% e 9-25%:
  il limite al numero di pod è la prenotazione, non l'uso.
- Config B: prenota meno e lascia i limiti; rischio OOM se 4 pod di un nodo arrivano insieme al picco
  (4 x 16 GiB > ~55 GiB allocabili). Si contano gli OOM.

**Config C** (C5-C, `c5c_mriqc_batch.py`, dopo C2): richiesta 1,5 CPU e 7 GiB, limiti 4 CPU e 16 GiB, 7 pod per
nodo, su **3 nodi** (gli altri due sono di FreeSurfer): il confronto con A e B va fatto per nodo. Motivo: con B i
nodi sono usati al 34-57% di CPU e al 9-17% di memoria mentre la memoria *prenotata* è all'87-95%; la memoria usata
ha mediana 4,6 GiB per pod. Rischio: il 25% dei soggetti di C5-A ha superato 7 GiB; si contano OOM e rilanci.

**Esito C5-C** (20 soggetti, 3 nodi, 6-7 pod per nodo): 1157 s, ~62 soggetti/h, **~20,7 soggetti/h per nodo**
contro ~18,3 di B (+13%); vita del pod mediana 735 s (B 600: più pod per nodo, ciascuno più lento), CPU mediana
1,14 core, memoria mediana 5,3 GiB e massima 11,1; 5/20 oltre la richiesta di 7 GiB, nessun OOM. Il guadagno per
nodo è modesto e il rischio di OOM cresce con soggetti più grandi o picchi simultanei: **B resta la scelta
prudente**, C conviene solo con memoria per classe di input (#19).

### Scalabilità verticale

- **Burst** (già in B e C): richiesta sotto il limite, il pod usa CPU e memoria libere del nodo nei picchi (MRIQC
  fino a 3,5-3,8 core).
- **VPA** in modo "Initial": richieste dei pod nuovi dall'uso passato. Non installato; tende a sottostimare i picchi
  di memoria e rende le misure meno ripetibili. In modo "Off" darebbe solo raccomandazioni, utili come confronto con
  `pod_metrics.py`.
- **Ridimensionamento a caldo** (in-place resize, con VPA `InPlaceOrRecreate`): poco utile qui, perché MRIQC e
  recon-all fissano processi e memoria all'avvio (`nprocs`, `mem_gb`, `-openmp`). Stato su RKE2 v1.36 non verificato.
- **Per job** (classi di worker scelte dall'input, punto #19 del piano): due ScaledJob per tool ("small"/"large") e
  Girder che manda ogni job alla classe giusta dalla risoluzione o dimensione dell'immagine. È la forma che si
  adatta a questi dati (memoria da 3,2 a 11,6 GiB sugli stessi parametri). Sviluppo per alfa-2.

## FreeSurfer (recon-all)

Più lungo (ore per soggetto): si esegue **in parallelo** ai test MRIQC su nodi dedicati, per recuperare tempo.

- Nodi: 2 worker con label e taint `neurogirder.io/tool=freesurfer` (li mette l'amministratore del cluster); il taint
  tiene fuori i pod MRIQC, così le misure dei due tool non si disturbano. Le prove MRIQC che seguono girano quindi
  su 3 nodi: va scritto accanto ai loro numeri.
- Componente `deploy/k8s/components/freesurfer-keda` (pull, un pod per job), licenza nel Secret `freesurfer-license`.
- Primo giro: 4 soggetti, `-all`, `openmp=4`, pod 4 CPU / 16 GiB (`c3_freesurfer_batch.py`); poi una seconda
  configurazione (es. 2 CPU con `openmp=2`, oppure `-parallel`) sugli stessi soggetti.

| Config | Pod | Parametri | Pod max | Prova |
|---|---|---|---|---|
| FS-A | 4 CPU, 16 GiB (= limite) | `openmp=4` | 2 per nodo dedicato | C3, 4 soggetti |
| FS-B | da decidere dopo FS-A | | | |

**Prima prova (2026-12-26): picco di memoria di SynthSeg.** recon-all 8.1 lancia `mri_synthseg` (SynthSeg 2.0 su
CPU, 4 thread) all'inizio: OOM a 16 GiB su 4/4 soggetti e a 26 GiB su almeno uno (25,1 GiB campionati prima della
morte), mentre il resto del processo resta sotto ~10 GiB. Il campionamento a 30 s di Prometheus non vede il picco
(i pod a 16 GiB risultano a 8,5-10 GiB): per la memoria massima serve il contatore del cgroup (`memory.peak`) o
l'evento OOM. Configurazione portata a richiesta 20 GiB / limite 45 GiB: lo scheduler prenota 20, il picco breve
usa la memoria libera del nodo. Rischio: due picchi insieme sullo stesso nodo (90 > ~55 GiB).

**Picchi di memoria dinamici: opzioni.**
- Richiesta sotto il limite (*burstable*): quella usata ora. Funziona finché i picchi dei pod di un nodo non
  coincidono; i pod che partono insieme fanno SynthSeg insieme.
- Swap del nodo per i pod burstable (`NodeSwap`, `LimitedSwap` nel kubelet): assorbe picchi brevi rallentandoli
  invece di uccidere il pod. Configurazione dei nodi (amministratore), stato su RKE2 v1.36 da verificare.
- Classi di worker e rilancio "consapevole" dell'OOM (#19, #62): un job ucciso per memoria torna in coda solo su
  una classe più grande invece di ripetere tre volte lo stesso errore.
- Ridurre il picco: meno thread a SynthSeg, o la variante "robust"/CPU più leggera se recon-all la espone (da
  verificare nelle opzioni di recon-all 8.1).


## Conclusioni

Da scrivere a fine prove: configurazione consigliata per tool, soggetti all'ora per nodo, margine di memoria,
cosa cambierebbe su un cluster diverso.
