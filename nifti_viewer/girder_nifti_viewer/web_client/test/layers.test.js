// Test (node --test) della logica pura del viewer a strati (`utils/layers.js`).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
    boundingBox, boxesOverlap, buildLabelLut, bidsEntities, compareRoute, moveLayer,
    parseCompareItems, parseDsegTsv, segmentationKind, sidecarTsvName,
    fileVoxel, voxelToMm, voxelValue, parseViewState, parseTriple, freesurferPreset, keyStep, round4,
} from '../utils/layers.js';

const A = 'a'.repeat(24);
const B = 'b'.repeat(24);

test('scelta della LUT dal nome', () => {
    for (const name of ['aseg.mgz', 'aparc+aseg.mgz', 'aparc.DKTatlas+aseg.mgz', 'wmparc.mgz', 'synthseg.rca.mgz', 'aseg.auto_noCCseg.mgz']) {
        assert.equal(segmentationKind(name), 'freesurfer', name);
    }
    for (const name of ['sub-01_dseg.nii.gz', 'sub-01_desc-lesion_mask.nii.gz', 'lesion_seg.nii']) {
        assert.equal(segmentationKind(name), 'labels', name);
    }
    // brainmask.mgz di FreeSurfer contiene intensita', non etichette
    for (const name of ['T1.mgz', 'brainmask.mgz', 'orig.mgz', 'sub-01_T1w.nii.gz']) {
        assert.equal(segmentationKind(name), 'image', name);
    }
});

test('ordine degli strati', () => {
    assert.deepEqual(moveLayer([1, 2, 3], 0, 1), [2, 1, 3]);
    assert.deepEqual(moveLayer([1, 2, 3], 2, -1), [1, 3, 2]);
    assert.deepEqual(moveLayer([1, 2, 3], 0, -1), [1, 2, 3]);
    assert.deepEqual(moveLayer([1, 2, 3], 2, 1), [1, 2, 3]);
});

test('dseg.tsv BIDS: nomi e colori', () => {
    const table = parseDsegTsv('index\tname\tcolor\r\n0\tbackground\tn/a\r\n3\tLesion\t#ff0000\r\n\r\nx\tbad\t\n');
    assert.deepEqual(table.get(3), { name: 'Lesion', rgb: [255, 0, 0] });
    assert.equal(table.get(0).rgb, null);
    assert.equal(table.size, 2);
    assert.equal(parseDsegTsv('foo\tbar\n1\t2\n').size, 0);
    assert.equal(sidecarTsvName('sub-01_dseg.nii.gz'), 'sub-01_dseg.tsv');
});

test('LUT: sfondo trasparente, nomi dalla tabella, etichette ignote colorate', () => {
    const lut = buildLabelLut([0, 17, 99], new Map([[17, { name: 'Left-Hippocampus', rgb: [220, 216, 20] }]]));
    assert.deepEqual(lut.I, [0, 17, 99]);
    assert.deepEqual(lut.A, [0, 255, 255]);
    assert.deepEqual([lut.R[1], lut.G[1], lut.B[1]], [220, 216, 20]);
    assert.equal(lut.names.get(17), 'Left-Hippocampus');
    assert.equal(lut.names.get(99), 'Label 99');
    // valori negativi e oltre il limite della texture sono esclusi, lo 0 c'e' sempre
    assert.deepEqual(buildLabelLut([-1, 5, 70000], null).I, [0, 5]);
});

test('URL di compare: solo id validi, senza duplicati', () => {
    assert.equal(compareRoute([A, B]), `nifti/compare?items=${A},${B}`);
    assert.deepEqual(parseCompareItems(`${A},${B},${A},../x,`), [A, B]);
    assert.deepEqual(parseCompareItems(undefined), []);
    assert.equal(parseCompareItems(Array.from({ length: 30 }, (_, i) => String(i).padStart(24, '0')).join(',')).length, 8);
});

test('bounding box in mm dall affine e sovrapposizione', () => {
    const identity = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
    const shifted = [[1, 0, 0, 100], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
    const flipped = [[-1, 0, 0, 5], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
    const dims = [3, 10, 10, 10];
    const a = boundingBox(identity, dims);
    assert.deepEqual(a, { min: [-0.5, -0.5, -0.5], max: [9.5, 9.5, 9.5] });
    assert.equal(boxesOverlap(a, boundingBox(shifted, dims)), false);
    assert.equal(boxesOverlap(a, boundingBox(flipped, dims)), true);
});

test('entita BIDS dai nomi delle cartelle', () => {
    assert.deepEqual(bidsEntities(['mri', 'sub-mni_ses-01', 'freesurfer']), { sub: 'sub-mni', ses: 'ses-01' });
    assert.deepEqual(bidsEntities(['anat', 'sub-02']), { sub: 'sub-02', ses: null });
    assert.deepEqual(bidsEntities(['stuff']), { sub: null, ses: null });
});

// PSR non cubico (MPRAGE sagittale 1x1x1.6 mm): l'ordine dei voxel del file non e' RAS
const PSR = [[0, 0, 1.6, -80], [-1, 0, 0, 95], [0, 1, 0, -95], [0, 0, 0, 1]];
const PSR_DIMS = [3, 191, 191, 101];

test('voxel del file dai mm con un volume permutato', () => {
    const mm = voxelToMm(PSR, [158, 142, 82]);
    assert.deepEqual(mm.map((v) => Math.round(v * 10) / 10), [51.2, -63, 47]);
    assert.deepEqual(fileVoxel(PSR, mm), [158, 142, 82]);
});

test('valore e "outside" sul voxel del file, non sulla griglia RAS', () => {
    const img = new Int16Array(191 * 191 * 101);
    img[180 + 150 * 191 + 90 * 191 * 191] = 7;
    // indice 180 sul primo asse: fuori da 101 (ultimo asse) ma dentro 191
    assert.equal(voxelValue(img, PSR_DIMS, fileVoxel(PSR, voxelToMm(PSR, [180, 150, 90]))), 7);
    assert.equal(voxelValue(img, PSR_DIMS, [0, 0, 101]), null);
    assert.equal(voxelValue(img, PSR_DIMS, [-1, 0, 0]), null);
    assert.equal(voxelValue([2], [3, 1, 1, 1], [0, 0, 0], 3, 1), 7);
});

test('URL condiviso: stato di vista e strati, andata e ritorno', () => {
    const state = {
        view: 1,
        at: [1.5, -18, 9.25],
        layers: [
            { colormap: 'gray', window: 255, level: 127.5, opacity: 1, kind: 'image', outline: false, visible: true },
            { colormap: 'hot', window: 254, level: 128, opacity: 0.4, kind: 'freesurfer', outline: true, visible: false },
        ],
    };
    const route = compareRoute([A, B], state);
    const params = Object.fromEntries(route.split('?')[1].split('&').map((kv) => kv.split('=')));
    assert.deepEqual(parseViewState(params), state);
});

test('URL condiviso: valori non validi scartati', () => {
    const got = parseViewState({ view: '9', at: '1,x,3', layers: 'evil,-1,a,7,<b>,0,1~' });
    assert.equal(got.view, null);
    assert.equal(got.at, null);
    assert.deepEqual(got.layers[0], { outline: false, visible: true });
    assert.deepEqual(parseViewState({}), { view: null, at: null, layers: [] });
    // una voce vuota occupa il suo posto: gli strati successivi non scorrono
    assert.equal(parseViewState({ layers: '~hot,1,1,1,image,0,1' }).layers[1].colormap, 'hot');
});

test('preset per i nomi di FreeSurfer', () => {
    for (const name of ['T1.mgz', 'orig.mgz', 'nu.mgz', 'norm.mgz']) {
        assert.deepEqual(freesurferPreset(name, true), { window: 255, level: 127.5 }, name);
    }
    assert.equal(freesurferPreset('brainmask.mgz', false).colormap, 'hot');
    assert.equal(freesurferPreset('brainmask.mgz', true).colormap, undefined);
    assert.equal(freesurferPreset('sub-01_T1w.nii.gz', true), null);
});

test('vai a, tasti e arrotondamento', () => {
    assert.deepEqual(parseTriple(' 1, -2.5  3 '), [1, -2.5, 3]);
    assert.equal(parseTriple('1 2'), null);
    assert.equal(parseTriple('a b c'), null);
    // passi [R, A, S]; convenzione radiologica: la sinistra dello schermo e' la destra del paziente
    assert.deepEqual(keyStep('ArrowLeft', 0), [1, 0, 0]);
    assert.deepEqual(keyStep('ArrowUp', 1), [0, 0, 1]);
    assert.deepEqual(keyStep('ArrowLeft', 2), [0, -1, 0]);
    assert.deepEqual(keyStep('PageUp', 0), [0, 0, 1]);
    assert.deepEqual(keyStep('PageDown', 2), [-1, 0, 0]);
    assert.equal(keyStep('KeyA', 0), null);
    assert.equal(round4(109.98765), 110);
    assert.equal(round4(0.000123456), 0.0001235);
});
