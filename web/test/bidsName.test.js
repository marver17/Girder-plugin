import assert from 'node:assert/strict';
import { test } from 'node:test';

import { describeImage, groupImages, matchesImage, layerTitle } from '../src/bidsName.js';

const raw = { id: '1', name: 'sub-01_ses-1_acq-mp_run-2_T1w.nii.gz', path: 'sub-01/ses-1/anat' };
const dseg = { id: '2', name: 'sub-01_ses-1_desc-aseg_dseg.nii.gz', path: 'derivatives/synthseg/sub-01/ses-1/anat' };
const fs = { id: '3', name: 'brain.mgz', path: 'derivatives/freesurfer/sub-01_ses-1/mri' };

test('nome BIDS a pezzi: suffisso, datatype, entita senza sub e ses', () => {
    const d = describeImage(raw);
    assert.deepEqual([d.title, d.datatype, d.group, d.type], ['T1w', 'anat', 'raw', 'volume']);
    assert.deepEqual(d.entities, [['acq', 'mp'], ['run', '2']]);
    assert.deepEqual([describeImage(dseg).tool, describeImage(dseg).type], ['synthseg', 'labels']);
    assert.deepEqual([describeImage(fs).title, describeImage(fs).entities], ['brain', []]);
});

test('gruppi: grezzi, poi un gruppo per tool; la ricerca vuole tutte le parole', () => {
    const rows = [dseg, fs, raw].map((c) => ({ ...c, ...describeImage(c) }));
    assert.deepEqual(groupImages(rows).map((g) => g.key), ['raw', 'freesurfer', 'synthseg']);
    assert.ok(matchesImage(rows[2], 'T1w run 2') && matchesImage(rows[2], ''));
    assert.ok(!matchesImage(rows[2], 'T1w run 3'));
});

test('titolo con soggetto e sessione, senza ripeterli', () => {
    const who = { sub: 'sub-01', ses: 'ses-1' };
    assert.equal(layerTitle('T1.mgz', who), 'sub-01 ses-1 · T1.mgz');
    assert.equal(layerTitle('sub-01_ses-1_T1w.nii.gz', who), 'sub-01 ses-1 · T1w.nii.gz');
    assert.equal(layerTitle('brain.mgz', { sub: null, ses: null }), 'brain.mgz');
});

test('FreeSurfer: prima i volumi utili, superfici a parte, intermedi in fondo', () => {
    const rows = ['rawavg.mgz', 'wmparc.mgz', 'T1.mgz', 'aseg.mgz', 'lh.pial'].map((name) => {
        const image = { name, path: 'derivatives/freesurfer/sub-01/mri' };
        return { ...image, ...describeImage(image), ...(name === 'lh.pial' ? { type: 'surface' } : {}) };
    });
    assert.deepEqual(groupImages(rows).map((g) => [g.key, g.rows.map((r) => r.name)]),
        [['freesurfer', ['T1.mgz', 'aseg.mgz', 'wmparc.mgz']], ['surfaces', ['lh.pial']], ['more', ['rawavg.mgz']]]);
});
