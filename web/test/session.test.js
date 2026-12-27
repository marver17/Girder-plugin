import assert from 'node:assert/strict';
import { test } from 'node:test';

import { groupFiles, inherits, intendedPaths, parameters, problems, shells } from '../src/session.js';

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
