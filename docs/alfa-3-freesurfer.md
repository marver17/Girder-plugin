# Alfa-3: suite FreeSurfer 8.1.0 come manifest

Analisi del 2026-12-27 (girder-architect, sola lettura; nessun comando FreeSurfer eseguito: memoria, tempi e modelli
presenti sono stime). Inventario in `freesurfer-worker/inventory/` (867 comandi; help di 41 candidati, non versionati).
Piano generale in `docs/piano-alfa-3.md`.

## 0. Prima di aggiungere comandi (passati all'agente dei manifest generici)

1. **Perdita di dati:** `runner.py` `_run_tree` lavora in `DIADEMA_SUBJECTS_DIR/<session>[-variante]/sub_ses` senza il
   nome del tool e fa `rmtree` all'inizio e alla fine: un altro tool della suite sulla stessa sessione cancellerebbe il
   soggetto recon-all tenuto sul worker. `DIADEMA_SUBJECTS_DIR` solo con `keep_subject_dir`, altrimenti `ctx.tmpdir`.
2. Gruppi `statistics` e `conversion`; estensioni `.mgz .stats .annot .label .lta .csv`.
3. `Dockerfile.push`: `WORKER_TOOLS` non deve nascondere i comandi nuovi; `WORKER_MANIFEST_DIR` sostituisce la cartella
   di serie, quindi deve contenere anche `freesurfer.yaml`.
4. `freesurfer.yaml` con `suite: {id: freesurfer, title: FreeSurfer, group: surface}`: impronta nuova, Test+Approve.
5. Fatto: `freesurfer-worker/license.txt` era ignorato da git ma non da `.dockerignore` (finiva nel contesto di build,
   non nell'immagine): aggiunto.

## 1. Criterio

Incluso un comando che il ricercatore lancia di sua iniziativa e che dà un risultato interpretabile. Classificazione
degli esclusi per nome (indicativa): 54 candidati; 130 passi interni di recon-all/longitudinale/samseg; 48 DICOM e
wrapper FSL/MINC/4dfp/NiftyReg; 40 atlanti e training; 39 ambiente e helper; 29 diffusione (lotto 4); 24 GUI; 503 altre
utility elementari, ricerca, legacy.

## 2. Comandi e lotti

Stato: **ora** = schema dopo il passo 1; **pos** = segnaposto posizionale; **der** = input dai derivati; **grp** =
analisi di gruppo; **no**.

**Lotto 1 (immagini grezze):**

| Comando | Compito | Input | CPU/GiB | Stato |
|---|---|---|---|---|
| `mri_synthstrip` | brain-extraction | qualsiasi anatomica | 4/8 | ora |
| `mri_synthseg` | segmentation | T1w, T2w, FLAIR | 4/28 | ora |
| `mri_synthsr` | other | qualsiasi contrasto | 4/16 | ora |
| `mri_segment_hypothalamic_subunits` (`--i`) | segmentation | T1w ~1 mm | 4/12 | ora |
| `mri_nu_correct.mni` | bias-correction | T1w | 1/8 | ora |
| `mri_sclimbic_seg` | segmentation | T1w | 4/12 | ora |
| `mri_easyreg` | registration | T2w/FLAIR → T1w | 4/28 | ora |
| `samseg` | segmentation, lesion | T1w (+T2w, FLAIR) | 4/16 | ora |
| `recon-all-clinical.sh` | surface | scansione clinica | 4/28 | ora |
| `mri_robust_register` | registration | due volumi | 2/8 | ora con `.lta` |
| `mri_synthmorph`, `mri_watershed`, `mri_normalize`, `mri_convert`, `mris_convert`, `mri_binarize`, `mri_mask`, `mri_info` | vari | | 1-4/4-28 | pos |

**Lotto 2 (sull'output di recon-all, der):** `segment_subregions` (thalamus, brainstem, hippo-amygdala),
hypothalamic e sclimbic in modo `--s`, `gtmseg`, `mri_segstats`, `mris_anatomical_stats`, `mris_ca_label`,
`mri_aparc2aseg`, `mri_surf2vol`, `mri_label2vol`, `mri_segcentroids`, `mri_vol2vol`, `mri_vol2surf`,
`mri_surf2surf`, `mri_easywarp`, `mri_gtmpvc` (PET).

**Lotto 3 (gruppo):** `asegstats2table`, `aparcstats2table`, `mris_preproc` (grp); `mri_glmfit` no (disegno FSGD
dell'utente).

**Lotto 4 / esclusi:** posizionali, diffusione (`dmri_*`, `trac-all`, `dt_recon`), PET, defacing (`mri_deface`,
`mideface`); no: `mri_robust_template`, `recon-all -base/-long`, `samseg-long` (l'unità è la sessione),
`mri_WMHsynthseg` (modello assente nell'immagine), `mri_histo_atlas_segment*` (atlante da scaricare?), `run_samseg`
(interno), `tkregister2`, `freeview` (GUI), `recon-any` (assente).

Ordine: sezione 0 → lotto 1a (synthstrip, synthseg, synthsr, hypothalamic) → 1b (nu_correct, sclimbic, easyreg, samseg,
recon-all-clinical, robust_register) → 2 → 3 → 4. Un run per comando su ds004199 per misurare memoria e nomi.

Limiti dopo il lotto 1: nessun parser generico di TSV/CSV per le metriche a schermo (`FILE_SUMMARIES` ha solo
`lstai_lesions`); il claim pull manda tutti i manifest (tetto 1 MB), da misurare con qualche decina.

## 3. Bozze dei manifest del lotto 1

Scelte comuni: `version_command` come `freesurfer.yaml`, `threads` in ogni file, blocco `qc` omesso finché non si
verifica la risoluzione dei nomi con `{entities}`. Posizione: `freesurfer-worker/manifests/<tool>.yaml`. Flag presi da
`freesurfer-worker/inventory/help/<cmd>.txt`.

```yaml
# fs-synthstrip.yaml
tool: fs-synthstrip
version: 1
runner: generic
cli: mri_synthstrip
name: SynthStrip
title: FreeSurfer SynthStrip
description: Skull stripping of a brain image of any contrast.
suite: {id: freesurfer, title: FreeSurfer, group: brain-extraction}
inputs:
  mode: roles
  layout: bids
  roles:
    image: {modalities: [T1w, T2w, FLAIR], min: 1, max: 1, flag: "-i"}
params:
  no_csf: {type: boolean, default: false, flag: "--no-csf", label: Exclude CSF from the brain border}
  border: {type: integer, default: 1, min: 0, max: 10, flag: "-b", label: "Mask border (mm)"}
  threads: {type: integer, min: 1, max: 32, default: null, optional: true, flag: "-t", label: CPU threads, limit: cpus, variant: false, advanced: true}
  timeout: {type: integer, default: 1800, min: 60, max: 14400, label: Timeout (seconds), advanced: true}
command: ["mri_synthstrip", "-o", "{work_dir}/{subject}/brain.nii.gz", "-m", "{work_dir}/{subject}/mask.nii.gz"]
version_command: ["recon-all", "--version"]
min_version: "8.1.0"
resources: {cpu: 4, memory_gb: 8, gpu: false}
results:
  files:
    outputs:
      - {path: brain.nii.gz, name: "{entities}_desc-brain_{suffix}.nii.gz", required: true, description: "Skull-stripped image."}
      - {path: mask.nii.gz, name: "{entities}_desc-brain{suffix}_mask.nii.gz", required: true, description: "Brain mask."}
display:
  - {widget: files, label: Images, suffix: .nii.gz}
```

```yaml
# fs-synthseg.yaml (memoria 28 GiB dal commento di freesurfer.yaml: misurare senza --parc/--robust)
tool: fs-synthseg
version: 1
runner: generic
cli: mri_synthseg
name: SynthSeg
title: FreeSurfer SynthSeg
description: Brain segmentation of a scan of any contrast and resolution.
suite: {id: freesurfer, title: FreeSurfer, group: segmentation}
inputs:
  mode: roles
  layout: bids
  roles:
    image: {modalities: [T1w, T2w, FLAIR], min: 1, max: 1, flag: "--i"}
params:
  parc: {type: boolean, default: false, flag: "--parc", label: Cortex parcellation}
  robust: {type: boolean, default: false, flag: "--robust", label: Robust mode (slower)}
  fast: {type: boolean, default: false, flag: "--fast", label: Fast mode}
  keepgeom: {type: boolean, default: true, flag: "--keepgeom", label: Keep the input geometry, advanced: true}
  v1: {type: boolean, default: false, flag: "--v1", label: Use SynthSeg 1.0, advanced: true}
  threads: {type: integer, min: 1, max: 32, default: null, optional: true, flag: "--threads", label: CPU threads, limit: cpus, variant: false, advanced: true}
  timeout: {type: integer, default: 7200, min: 300, max: 43200, label: Timeout (seconds), advanced: true}
command: ["mri_synthseg", "--o", "{work_dir}/{subject}/dseg.nii.gz", "--vol", "{work_dir}/{subject}/volumes.csv", "--qc", "{work_dir}/{subject}/qc.csv"]
version_command: ["recon-all", "--version"]
min_version: "8.1.0"
resources: {cpu: 4, memory_gb: 28, gpu: false}
results:
  files:
    outputs:
      - {path: dseg.nii.gz, name: "{entities}_desc-synthseg{suffix}_dseg.nii.gz", required: true, description: "SynthSeg segmentation."}
      - {path: volumes.csv, name: "{entities}_desc-synthseg{suffix}_volumes.tsv", required: true}
      - {path: qc.csv, name: "{entities}_desc-synthseg{suffix}_qc.tsv"}
display:
  - {widget: files, label: Segmentation, suffix: .nii.gz}
  - {widget: files, label: Volumes, suffix: .tsv}
```

```yaml
# fs-synthsr.yaml
tool: fs-synthsr
version: 1
runner: generic
cli: mri_synthsr
name: SynthSR
title: FreeSurfer SynthSR
description: "Synthetic 1 mm MP-RAGE from a scan of any contrast. Synthetic image, not an acquisition."
suite: {id: freesurfer, title: FreeSurfer, group: other}
inputs:
  mode: roles
  layout: bids
  roles:
    image: {modalities: [T1w, T2w, FLAIR], min: 1, max: 1, flag: "--i"}
params:
  lowfield: {type: boolean, default: false, flag: "--lowfield", label: Low-field scan}
  disable_sharpening: {type: boolean, default: false, flag: "--disable_sharpening", label: Disable unsharp masking, advanced: true}
  disable_flipping: {type: boolean, default: false, flag: "--disable_flipping", label: Disable flipping augmentation, advanced: true}
  v1: {type: boolean, default: false, flag: "--v1", label: Use the version 1 model, advanced: true}
  threads: {type: integer, min: 1, max: 32, default: null, optional: true, flag: "--threads", label: CPU threads, limit: cpus, variant: false, advanced: true}
  timeout: {type: integer, default: 7200, min: 300, max: 43200, label: Timeout (seconds), advanced: true}
command: ["mri_synthsr", "--o", "{work_dir}/{subject}/synthsr.nii.gz"]
version_command: ["recon-all", "--version"]
min_version: "8.1.0"
resources: {cpu: 4, memory_gb: 16, gpu: false}
results:
  files:
    outputs:
      - {path: synthsr.nii.gz, name: "{entities}_desc-synthsr{suffix}_T1w.nii.gz", required: true, description: "Synthetic MP-RAGE."}
display:
  - {widget: files, label: Images, suffix: .nii.gz}
```

```yaml
# fs-hypothalamus.yaml
tool: fs-hypothalamus
version: 1
runner: generic
cli: mri_segment_hypothalamic_subunits
name: Hypothalamic subunits
title: FreeSurfer hypothalamic subunits
description: Segmentation of the hypothalamic subunits on a T1w of about 1 mm.
suite: {id: freesurfer, title: FreeSurfer, group: segmentation}
inputs:
  mode: roles
  layout: bids
  roles:
    t1w: {modalities: [T1w], min: 1, max: 1, flag: "--i"}
params:
  threads: {type: integer, min: 1, max: 32, default: null, optional: true, flag: "--threads", label: CPU threads, limit: cpus, variant: false, advanced: true}
  timeout: {type: integer, default: 3600, min: 300, max: 21600, label: Timeout (seconds), advanced: true}
command: ["mri_segment_hypothalamic_subunits", "--o", "{work_dir}/{subject}/dseg.nii.gz", "--vol", "{work_dir}/{subject}/volumes.csv"]
version_command: ["recon-all", "--version"]
min_version: "8.1.0"
resources: {cpu: 4, memory_gb: 12, gpu: false}
results:
  files:
    outputs:
      - {path: dseg.nii.gz, name: "{entities}_desc-hypothalamus_dseg.nii.gz", required: true, description: "Hypothalamic subunits."}
      - {path: volumes.csv, name: "{entities}_desc-hypothalamus_volumes.tsv", required: true}
display:
  - {widget: files, label: Results, suffix: .tsv}
```

Lotto 1b (bozze da completare allo stesso modo, dettagli nel rapporto dell'architetto):
- `fs-sclimbic` (`mri_sclimbic_seg --i --o --write_volumes`, `--conform --write_qa_stats`, avanzati `--keep_ac --7T`);
  nome del file di statistiche non verificato.
- `fs-nu-correct` (`mri_nu_correct.mni --i --o`, `--n`, `--ants-n4`, avanzato `--cm`); `desc-n3` fuorviante con N4:
  meglio `desc-nucorrect`.
- `fs-easyreg` (ruoli `moving` T2w/FLAIR `--flo` e `fixed` T1w `--ref`; output `--flo_reg --fwd_field --bak_field`
  e segmentazioni; `--affine_only`, avanzato `--autocrop`); campi forse assenti con `--affine_only`; il sidecar
  generico scrive `SpatialReference: orig`, sbagliato per l'immagine registrata.
- `fs-samseg` (`--t1w`, `--t2w`/`--flair` facoltativi, `--lesion --pallidum-separate`, avanzato `--save-posteriors`;
  `results.tree`); `--lesion-mask-pattern` composto non esposto; con `tree` verificare che `samseg --o` crei la
  cartella e che il widget non resti vuoto.
- `fs-recon-clinical` (`recon-all-clinical.sh -i -subjid -sdir -threads`, `results.tree` con le esclusioni di
  `freesurfer.yaml`; ore di calcolo).

## 4. Schema per il lotto 2

- Blocco `inputs.subject_dir: {pipeline: freesurfer, require: [mri/norm.mgz, mri/aseg.mgz, surf/lh.white]}`, non un
  ruolo; `roles: {}` ammesso se c'è `subject_dir`; enum come segnaposto in `command` (`thalamus`).
- Server: risolve `derivatives/freesurfer[-variante]/sub/ses` nel dataset, mai da un id del client; riusa
  `_download_dataset`, `listJobFolder` e `params.derivative`.
- Worker: scarica in `ctx.tmpdir`, `SUBJECTS_DIR={work_dir}`, link a `fsaverage` quando serve.
- Output: solo i file nuovi, in `derivatives/<tool>/`, mai dentro `derivatives/freesurfer`.
- Variante: un solo candidato completo (tutti i `require` e `tree_uploaded`) si usa; più candidati → 400 con l'elenco;
  il dry-run del batch elenca le sessioni senza soggetto o ambigue; provenienza con variante, versione e job d'origine.
- Rischi: test negativi di accesso (senza READ, job token fuori dalla cartella, altro dataset); chi ha WRITE sui
  derivati può modificare il soggetto (dirlo nella provenienza); alberi incompleti; centinaia di MB per job con volti e
  anatomia sul worker, pulizia anche su errore.
- Lotto 3: `inputs.derivative` scarica solo i parquet di MRIQC; servono `inputs.include`, un segnaposto che si espande
  in più argomenti e la conversione in TSV.

## 5. Licenze

- `license.txt` richiesta a runtime da recon-all e dai binari (montata, mai nell'immagine); per i tool Python (synth*,
  easyreg) non verificato: il worker la richiede per tutta la suite; la guida dice che ogni istituto usa la propria.
- Modelli extra (`mri_WMHsynthseg`, atlanti istologici, forse `mri_deface`): condizioni da controllare prima di
  includerli.
- `mri_vol2vol --mni152reg` richiede FSL (assente, licenza non commerciale).
- Ogni tool DL chiede la propria citazione: nella pagina della guida.

## 6. Decisioni dell'utente (2026-12-27)

1. Più immagini dello stesso tipo: **si sistema in alfa-3**. Mai scelta silenziosa: il dry-run (sessione e batch)
   elenca le sessioni ambigue e si sceglie una regola (tutte, `run-` più alto, pattern su `acq-`) o il file.
2. SAMSEG: **restano i nomi FreeSurfer** (albero di `samseg --o`).
3. Lotto 2 (output di recon-all): **si valuta strada facendo**.
4. **Una cartella per comando** (`derivatives/fs-synthseg/`), sempre conforme a BIDS-Derivatives (nomi, sidecar,
   `dataset_description.json`, `GeneratedBy`, `Sources`).

## 7. Lotto 1: manifest scritti, da verificare con un run vero (2026-12-27)

Dieci file in `freesurfer-worker/manifests/`, copiati nell'immagine dal `Dockerfile.push`. Nessuna immagine costruita,
nessun comando eseguito. Flag presenti nell'help di ciascun comando. Per tutti: memoria, tempo, richiesta della
licenza e Test + Approve sullo stack.

| Tool | Da verificare |
|---|---|
| `fs-synthstrip` | che la maschera sia binaria nella griglia dell'input |
| `fs-synthseg` | memoria senza `--parc`/`--robust`; colonne di `--vol`/`--qc` (la prima è il nome del file, `image_0`) |
| `fs-synthsr` | memoria; geometria a 1 mm |
| `fs-hypothalamus` | colonne del CSV dei volumi |
| `fs-sclimbic` | **nome del file di `--write_volumes`** (ipotesi `sclimbic.stats`, facoltativo); `--write_qa_stats` non esposto: nome ignoto |
| `fs-nu-correct` | che `mri_nu_correct.mni` scriva `.nii.gz` e che i programmi MNI siano nell'immagine |
| `fs-easyreg` | campi (`--fwd_field`/`--bak_field`) in `.nii.gz`, assenti con `--affine_only`?; che `--ref_seg`/`--flo_seg` vengano creati. Segmentazione della T1w e matrici affini non raccolte |
| `fs-samseg` | **che `samseg --o` crei la cartella**; nomi dei file (`samseg.stats` nella radice); memoria con `--lesion` |
| `fs-recon-clinical` | nomi in `stats/` (riassunto `freesurfer_stats`), durata, memoria, dimensione dell'albero |
| `fs-robust-register` | **`--mapmov` in `.nii.gz`**; `--satit` è sempre passato (richiesto da ROB/ROBENT): che NMI/MI lo ignorino; non registra due immagini dello stesso tipo (ruoli T2w/FLAIR -> T1w) |

Scelta su più immagini: `selection` (§6.1, regole `all`, `highest-run`, `acq:`, `modality:` in ordine) si applica dove i candidati superano `auto` (non solo `max`: recon-all
accetta 10 T1w ma ne prendeva una). Coorte, QC e matrice non includono ancora i tool `fs-*`.
