# Piano alfa-3: suite di comandi, pilota FreeSurfer

Decisione dell'utente del 2026-12-27: in alfa-3 si porta come manifest l'intera suite di comandi di FreeSurfer
(immagine del worker `freesurfer/freesurfer:8.1.0`), come prova che aggiungere una suite è solo scrivere manifest.
Proposta generale e parere del ricercatore in `docs/proposta-suite-comandi.md`.

## Passi

1. **Manifest generici** (in corso): `suite`, `group` a vocabolario chiuso, `cli` libera, `advanced`, nomi con
   entità, datatype dall'input, `WORKER_MANIFEST_DIR`, thread dal cgroup, tool offerti nel Test, client
   `h.freesurfer.<comando>`.
2. **Inventario** dei comandi di FreeSurfer 8.1.0 dall'immagine (in corso, sul cluster): `bin`, versione, `--help`.
3. **Classificazione** dei comandi:
   - su immagini grezze della sessione (es. `mri_synthseg`, `mri_synthstrip`, `samseg`, `mri_synthsr`);
   - sull'output di recon-all (soggetto FreeSurfer: `mri_segstats`, `mris_anatomical_stats`, sottocampi
     ippocampali/talamici, `mri_sclimbic_seg`, `gtmseg`) → servono gli **input dai derivati**;
   - a livello di gruppo (`asegstats2table`, `aparcstats2table`, `mris_preproc`, `mri_glmfit`) → analisi di gruppo
     (`targets.py`);
   - utilità di conversione (`mri_convert`, `mris_convert`, `mri_vol2vol`): utili solo dentro catene;
   - esclusi: GUI (`freeview`, `tkregister2`), comandi a testo libero o che caricano script.
4. **Input dai derivati** (anticipato dal passo 5 della proposta, richiesto dal ricercatore): ruolo
   `from: derivative` con la directory del soggetto FreeSurfer come input, controlli di accesso e test negativi.
5. **Manifest dei comandi** in `freesurfer-worker/manifests/` (uno per comando, `suite: freesurfer`), Test+Approve
   dell'admin per ciascuno.
6. **App**: catalogo a pagina intera (per compito, ricerca, non applicabili disabilitati con il motivo, recenti),
   selettori dai `roles`, anteprima copiabile, matrice con le sole colonne usate.
7. **Prove**: un run per comando su dati sintetici o ds004199, registro in `docs/registro-test-alfa.md`, guida
   `guide/content/tools/freesurfer.md` con il catalogo.

Versione: alfa-3 parte dopo la chiusura delle prove di alfa-2 sul cluster; i bump di versione si decidono allora.
