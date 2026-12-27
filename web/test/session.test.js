import assert from 'node:assert/strict';
import { test } from 'node:test';

import { groupFiles, inherits, intendedPaths, parameters, problems, shells,
    cleanLog, errorLine, shortVersion,
    imageMetadata,
} from '../src/session.js';

const file = (name, datatype, extra = {}) => ({ id: name, name, datatype, size: 1, ...extra });
const meta = (volumes, more = {}) => ({ nifti: { meta: { dimensions: [64, 64, 30, volumes], ...more } } });

const BOLD = 'sub-01_ses-1_task-rest_run-2_bold.nii.gz';
const DWI = 'sub-01_ses-1_dwi.nii.gz';
const FILES = [
    file(BOLD, 'func', meta(100, { time_units: 'sec', pixelSpacing: [3, 3, 3, 2] })),
    file('sub-01_ses-1_task-rest_run-2_events.tsv', 'func'),
    file(DWI, 'dwi', meta(3)),
    file('sub-01_ses-1_dwi.bval', 'dwi'),
    file('sub-01_ses-1_dwi.json', 'dwi'),
    file('sub-01_ses-1_scans.tsv', 'other'),
];

test('gruppi: sidecar agganciati, events per entita\', il resto a parte', () => {
    const [func, dwi, other] = groupFiles(FILES);
    assert.deepEqual(func.images[0].sidecars.map((f) => f.name), ['sub-01_ses-1_task-rest_run-2_events.tsv']);
    assert.deepEqual(dwi.images[0].sidecars.map((f) => f.name), ['sub-01_ses-1_dwi.bval', 'sub-01_ses-1_dwi.json']);
    assert.equal(other.others.length, 1);
});

test('ereditarieta\' BIDS', () => {
    assert.ok(inherits('task-rest_bold.json', BOLD));
    assert.ok(inherits('bold.json', BOLD));
    assert.ok(!inherits('task-nback_bold.json', BOLD));
    assert.ok(!inherits('T1w.json', BOLD));
    assert.ok(inherits('dwi.bval', DWI));
});

test('parametri e problemi', () => {
    const [func, dwi] = groupFiles(FILES, [file('task-rest_bold.json', 'inherited')]);
    const bold = Object.fromEntries(parameters(func.images[0], { sidecar: { TaskName: 'rest' } }));
    assert.deepEqual([bold.Task, bold.Run, bold.TR, bold.Duration, bold['events.tsv']],
        ['rest', '2', '2 s', '200 s', 'present']);
    assert.deepEqual(problems(func.images[0], {}), []);
    const d = Object.fromEntries(parameters(dwi.images[0], { bvals: [0, 995, 1000] }));
    assert.deepEqual([d.Directions, d['b-values']], ['2', '0 ×1, 1000 ×2']);
    assert.deepEqual(problems(dwi.images[0], { bvals: [0, 1000], broken: ['sub-01/x.nii.gz'] }), [
        '.bval has 2 values, the image has 3 volumes.', 'No .bvec file.',
        'IntendedFor points to a missing file: sub-01/x.nii.gz']);
    const bare = groupFiles([file('sub-01_T1w.nii.gz', 'anat')])[0].images[0];
    assert.equal(problems(bare, {}).length, 2); // header e sidecar
    assert.equal(shells([0, 0]).directions, 0);
});

test('IntendedFor: URI BIDS, forma relativa al soggetto, altri dataset ignorati', () => {
    assert.deepEqual(intendedPaths(['bids::sub-01/ses-1/func/a.nii.gz', 'ses-2/dwi/b.nii.gz', 'bids:other:x'], 'sub-01'),
        ['sub-01/ses-1/func/a.nii.gz', 'sub-01/ses-2/dwi/b.nii.gz']);
    assert.deepEqual(intendedPaths(undefined, 'sub-01'), []);
});

test('riga di errore del log: senza ANSI, non la chiusura generica del worker', () => {
    const log = 'MRIQC running\n\x1b[31;1mValueError: synthetic bad header\x1b[0m\r\ncleaning up\n'
        + 'mriqc finished in 3 s (exit 1)\nError: RuntimeError: mriqc failed (exit 1)\n';
    assert.equal(errorLine(log), 'ValueError: synthetic bad header');
    assert.equal(errorLine('step 1\nError: RuntimeError: mriqc failed (exit 1)\n'),
        'Error: RuntimeError: mriqc failed (exit 1)');
    assert.equal(errorLine(''), '');
    assert.equal(cleanLog('\x1b]0;title\x07a\x1b[2Kb'), 'ab');
    assert.equal(shortVersion('MRIQC v25.1.0'), '25.1.0');
    assert.equal(shortVersion('freesurfer-linux-ubuntu22_x86_64-8.1.0-20250807-abc'), '8.1.0');
    assert.equal(shortVersion(undefined), '');
});

test('metadati di un\'immagine: entita\' del nome, header e solo i campi di acquisizione del sidecar', () => {
    const image = { file: { name: 'sub-01_task-rest_bold.nii.gz',
        nifti: { meta: { dimensions: [4, 4, 4, 10], pixelSpacing: [2, 2, 2, 1.5], orientation: 'RAS' } } } };
    const groups = Object.fromEntries(imageMetadata(image, { FlipAngle: 90, EchoTime: 0.03,
        InstitutionName: 'x', AcquisitionDateTime: 'y' }));
    assert.deepEqual(groups['File name'], [['sub', '01'], ['task', 'rest'], ['suffix', 'bold']]);
    assert.deepEqual(groups['NIfTI header'], [['Dimensions', '4 × 4 × 4 × 10'], ['Voxel size', '2 × 2 × 2 mm'],
        ['Orientation', 'RAS']]);
    assert.deepEqual(groups.Sidecar, [['EchoTime', '0.03'], ['FlipAngle', '90']]);
});
