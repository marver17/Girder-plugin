/**
 * Definizione del tool MRI QC (MRIQC)
 *
 * Ogni tool è un oggetto con:
 *   id          → usato nella route REST: POST /diadema_pipeline/session/:folderId/run/:id
 *   label       → etichetta visibile nell'UI
 *   icon        → classe icona Girder (font-awesome subset)
 *   description → testo descrittivo nel radio item
 *   resultField → prefisso dei campi sull'item (es. diadema_mriqc_results)
 *   workerNote  → nota sul container richiesto (informativa)
 *   params[]    → lista parametri del form Advanced
 *
 * Ogni param ha:
 *   name     → key inviata al backend come query param
 *   label    → etichetta nel form
 *   type     → 'text' | 'number' | 'select' | 'checkbox'
 *   default  → valore di default
 *   options  → array di {value, label} per type='select'
 *   min/max  → per type='number'
 *   hint     → tooltip/small text opzionale
 */

const MriqcTool = {
    id: 'mriqc',
    label: 'MRI QC',
    icon: 'icon-chart-bar',
    description: 'MRIQC – Image Quality Metrics for structural and functional MRI',
    resultField: 'diadema_mriqc',
    workerNote: 'Requires the diadema-mriqc-worker container (nipreps/mriqc)',

    params: [
        {
            name: 'participantLabel',
            label: 'Participant Label',
            type: 'text',
            default: '',
            hint: 'BIDS label without the sub- prefix (e.g. 003). '
                + 'Leave empty to detect it automatically: file name → parent folder → hierarchy.',
        },
        {
            name: 'modality',
            label: 'MRI modality',
            type: 'select',
            default: '',
            hint: 'Filter on the session files. Empty: all modalities, detected from the file name.',
            options: [
                { value: '',     label: 'All (auto-detected)' },
                { value: 'T1w',  label: 'T1-weighted (T1w)' },
                { value: 'T2w',  label: 'T2-weighted (T2w)' },
                { value: 'bold', label: 'BOLD fMRI' },
                { value: 'dwi',  label: 'Diffusion (DWI)' },
            ],
        },
        {
            name: 'timeout',
            label: 'Timeout (seconds)',
            type: 'number',
            default: 1800,
            min: 300,
            max: 7200,
            hint: 'MRIQC typically takes 5-30 min. Default: 30 min.',
        },
        {
            name: 'derivativesRootId',
            label: 'Dataset root (folder ID)',
            type: 'text',
            default: '',
            hint: 'Girder ID of the BIDS dataset root folder (e.g. 64a1b2c3...). '
                + 'Leave empty to estimate it automatically: walks up the hierarchy looking for '
                + 'dataset_description.json.',
        },
    ],
};

export default MriqcTool;
