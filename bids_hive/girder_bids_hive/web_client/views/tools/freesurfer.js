/**
 * Definizione del tool FreeSurfer recon-all
 */

const FreesurferTool = {
    id: 'freesurfer',
    label: 'FreeSurfer',
    icon: 'icon-cog',
    description: 'recon-all – Cortical and subcortical segmentation',
    resultField: 'diadema_freesurfer',
    workerNote: 'Requires the freesurfer-worker container (freesurfer/freesurfer)',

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
            name: 'directive',
            label: 'recon-all directive',
            type: 'select',
            default: '-all',
            hint: '-all runs the full pipeline (~6-10 hours).',
            options: [
                { value: '-all',       label: '-all (full pipeline)' },
                { value: '-autorecon1', label: '-autorecon1 (motion correction + skull strip)' },
                { value: '-autorecon2', label: '-autorecon2 (surface tessellation)' },
                { value: '-autorecon3', label: '-autorecon3 (cortical parcellation)' },
            ],
        },
        {
            name: 'openmpThreads',
            label: 'OpenMP threads',
            type: 'number',
            default: 4,
            min: 1,
            max: 32,
            hint: 'Increase to speed up on multi-core machines.',
        },
        {
            name: 'extraFlags',
            label: 'Extra flags',
            type: 'text',
            default: '',
            hint: 'E.g. -no-isrunning -cw256. Leave empty for the default.',
        },
        {
            name: 'derivativesRootId',
            label: 'Dataset root (folder ID)',
            type: 'text',
            default: '',
            hint: 'Girder ID of the BIDS dataset root folder. '
                + 'Leave empty to estimate it automatically.',
        },
    ],
};

export default FreesurferTool;
