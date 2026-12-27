// Manifest finti (dati inventati): una suite di 30 comandi che l'app deve gestire senza codice proprio.
const GROUPS = ['bias-correction', 'brain-extraction', 'registration', 'segmentation', 'diffusion'];
const NAMES = ['3dSkullStrip', '@SSwarper', '3dAllineate', 'N4BiasFieldCorrection',
    ...Array.from({ length: 26 }, (_, i) => `3dSynth${String(i + 1).padStart(2, '0')}`)];

const PARAMS = Object.fromEntries(Array.from({ length: 30 }, (_, i) => [`p${i}`, {
    type: 'integer', label: `Setting ${i}`, default: i, min: 0, max: 100, flag: `-s${i}`,
    ...(i >= 5 && { advanced: true }),
}]));

const command = (name, i) => ({
    tool: `afni-${String(i).padStart(2, '0')}`, version: 1, cli: name, name, title: `AFNI ${name}`,
    description: `Synthetic command ${i}: ${i === 0 ? 'removes the skull' : 'does a made-up step'}`,
    suite: { id: 'afni', title: 'AFNI', group: GROUPS[i % GROUPS.length] }, level: 'session',
    inputs: { mode: 'roles', layout: 'bids', roles: { t1w: { modalities: ['T1w'], min: 1, max: 1, flag: '-i' } } },
    params: {}, display: [], min_version: '24.0',
    outputs: [{ name: 'desc-brain_mask.nii.gz' }, { name: 'desc-qc_report.json', optional: true }],
});

export const SUITE = Object.fromEntries(NAMES.map((name, i) => [command(name, i).tool, command(name, i)]));
// il primo ha due ruoli multipli e 30 parametri
SUITE['afni-00'] = { ...SUITE['afni-00'], params: PARAMS, inputs: { mode: 'roles', layout: 'bids', roles: {
    t1w: { modalities: ['T1w'], min: 1, max: 3, auto: 1, flag: '-anat' },
    bold: { modalities: ['bold'], min: 0, max: 4, auto: 2, flag: '-epi' },
} } };
// il terzo vuole una modalita' che le sessioni di prova non hanno
SUITE['afni-02'] = { ...SUITE['afni-02'], inputs: { mode: 'roles', layout: 'bids',
    roles: { flair: { modalities: ['FLAIR'], min: 1, max: 1, flag: '-flair' } } } };
