/**
 * Definizione del tool LST-AI (Lesion Segmentation Tool)
 */

const LstaiTool = {
    id: 'lstai',
    label: 'LST-AI',
    icon: 'icon-search',
    description: 'LST-AI – Automatic WM lesion segmentation with deep learning',
    resultField: 'diadema_lstai',
    workerNote: 'Requires an LST-AI worker and an approved manifest (Workers)',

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
            name: 'inputType',
            label: 'Input type',
            type: 'select',
            default: 'T1+FLAIR',
            hint: 'T1+FLAIR gives a more accurate segmentation.',
            options: [
                { value: 'T1+FLAIR', label: 'T1 + FLAIR (recommended)' },
                { value: 'T1 only',  label: 'T1 only' },
            ],
        },
    ],
};

export default LstaiTool;
