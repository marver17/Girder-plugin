// Test (node --test) della logica pura del viewer a strati (`utils/layers.js`).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
    boundingBox, boxesOverlap, buildLabelLut, bidsEntities, compareRoute, moveLayer,
    parseCompareItems, segmentationKind, sidecarTsvName,
    fileVoxel, voxelToMm, voxelValue, parseViewState, parseTriple, freesurferPreset, keyStep, round4, remapLayers, sharedSpace, findDataset, relPath, toLabel16, shortcutKey, decodedBytes, trimLru, switchLayers, addVolumes, MAX_LAYERS,
    asLabel16, sharedCopy, layerParam, layerViewState, sidecarCandidates, firstAccepted, skippedNotice, loadFailedText,
} from '../utils/layers.js';

const A = 'a'.repeat(24);
const B = 'b'.repeat(24);

test('scelta della LUT dal nome', () => {
    for (const name of ['ribbon.mgz', 'lh.ribbon.mgz', 'rh.ribbon.mgz', 'aseg.mgz', 'aparc+aseg.mgz', 'aparc.DKTatlas+aseg.mgz', 'wmparc.mgz', 'synthseg.rca.mgz', 'aseg.auto_noCCseg.mgz']) {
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

test('sidecarTsvName: il tsv accanto al volume', () => {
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

const layer = (id, path, name) => ({ id, path, name });
const remap = (layers, from, to, candidates) => remapLayers(layers, from, to, candidates);
const S1 = { sub: 'sub-01', ses: 'ses-01' };
const S2 = { sub: 'sub-02', ses: 'ses-02' };

test('rimappa degli strati per nome BIDS: dati di partenza, derivati, FreeSurfer piatto e varianti', () => {
    const layers = [
        layer('a', 'sub-01/ses-01/anat', 'sub-01_ses-01_T1w.nii.gz'),
        layer('b', 'derivatives/freesurfer/sub-01_ses-01/mri', 'aseg.mgz'),
        layer('c', 'derivatives/lstai-fast/sub-01/ses-01/anat', 'sub-01_ses-01_desc-lesion_mask.nii.gz'),
        layer('d', 'sub-01/ses-01/anat', 'sub-01_ses-01_FLAIR.nii.gz'),
    ];
    const candidates = [
        layer('A', 'sub-02/ses-02/anat', 'sub-02_ses-02_T1w.nii.gz'),
        layer('B', 'derivatives/freesurfer/sub-02_ses-02/mri', 'aseg.mgz'),
        // altra variante del tool: non deve sostituire quella richiesta
        layer('X', 'derivatives/lstai/sub-02/ses-02/anat', 'sub-02_ses-02_desc-lesion_mask.nii.gz'),
        layer('C', 'derivatives/lstai-fast/sub-02/ses-02/anat', 'sub-02_ses-02_desc-lesion_mask.nii.gz'),
    ];
    assert.deepEqual(remap(layers, S1, S2, candidates), ['A', 'B', 'C', null]);
});

test('rimappa: sessioni presenti o assenti, confini delle etichette, strati di altri soggetti', () => {
    const flat = [layer('a', 'sub-1/anat', 'sub-1_T1w.nii.gz')];
    const target = [
        layer('wrong', 'sub-20/ses-01/anat', 'sub-20_ses-01_acq-x_T1w.nii.gz'),
        layer('A', 'sub-2/ses-01/anat', 'sub-2_ses-01_T1w.nii.gz'),
    ];
    assert.deepEqual(remap(flat, { sub: 'sub-1', ses: null }, { sub: 'sub-2', ses: 'ses-01' }, target), ['A']);
    assert.deepEqual(remap([target[1]], { sub: 'sub-2', ses: 'ses-01' }, { sub: 'sub-1', ses: null }, flat), ['a']);
    // sub-1 non e' sub-10: lo strato di un altro soggetto non si rimappa
    assert.deepEqual(remap([layer('z', 'sub-10/anat', 'sub-10_T1w.nii.gz')], { sub: 'sub-1', ses: null },
        { sub: 'sub-2', ses: null }, [layer('A', 'sub-2/anat', 'sub-20_T1w.nii.gz')]), [null]);
    // un volume senza soggetto (template di gruppo) resta
    assert.deepEqual(remap([layer('t', 'derivatives/atlas', 'MNI152.nii.gz')], S1, S2, []), ['t']);
});

test('stesso spazio di riferimento solo con lo stesso space-', () => {
    assert.equal(sharedSpace('a_space-MNI152_T1w.nii', 'b_space-MNI152_mask.nii'), true);
    assert.equal(sharedSpace('a_space-MNI152_T1w.nii', 'b_space-fsaverage.nii'), false);
    assert.equal(sharedSpace('a_T1w.nii', 'b_T1w.nii'), false);
});

test('strato di un\'altra sessione dello stesso soggetto: resta mancante, non si scambia sessione', () => {
    const other = layer('o', 'sub-01/ses-02/anat', 'sub-01_ses-02_T1w.nii.gz');
    const candidates = [layer('A', 'sub-02/ses-01/anat', 'sub-02_ses-01_T1w.nii.gz')];
    assert.deepEqual(remap([other], S1, { sub: 'sub-02', ses: 'ses-01' }, candidates), [null]);
});

// cartelle finte: la catena va dalla piu' vicina alla radice
const folders = (...names) => names.map((name) => ({ _id: name, name }));
const lookup = (tree) => async (parent, name) => ((tree[parent._id] || []).includes(name)
    ? [{ _id: `${parent._id}/${name}`, name }] : []);

test('radice del dataset: genitore di sub-*, derivati li o accanto a rawdata, mai piu su', async () => {
    const chain = folders('anat', 'sub-01', 'ds', 'study', 'collection');
    let got = await findDataset(chain, lookup({ ds: ['derivatives'], collection: ['derivatives'] }));
    assert.deepEqual([got.root._id, got.derivatives._id], ['ds', 'ds/derivatives']);
    // senza derivati non si risale fino alla collection
    got = await findDataset(chain, lookup({ study: ['derivatives'], collection: ['derivatives'] }));
    assert.deepEqual([got.root._id, got.derivatives], ['ds', null]);

    const raw = folders('anat', 'sub-01', 'rawdata', 'study', 'collection');
    got = await findDataset(raw, lookup({ study: ['derivatives'] }));
    assert.deepEqual([got.root._id, got.derivatives._id], ['rawdata', 'study/derivatives']);
    assert.equal(relPath(raw, got), 'sub-01/anat');

    const derived = folders('anat', 'sub-01', 'tool', 'derivatives', 'study', 'collection');
    got = await findDataset(derived, lookup({ study: ['derivatives', 'rawdata'] }));
    assert.equal(got.root._id, 'study/rawdata');
    assert.equal(relPath(derived, got), 'derivatives/tool/sub-01/anat');

    assert.equal((await findDataset(folders('stuff', 'collection'), lookup({}))).root, null);
});

test('label int32/float32 convertite a 16 bit senza perdita', () => {
    const i32 = toLabel16(Int32Array.from([0, 17, 2035]));
    assert.ok(i32 instanceof Int16Array);
    assert.deepEqual([...i32], [0, 17, 2035]);
    assert.ok(toLabel16(Float32Array.from([0, 40000])) instanceof Uint16Array);
    assert.deepEqual([...toLabel16(Float32Array.from([1, 2]), 2, 1)], [3, 5]);
    assert.equal(toLabel16(Float32Array.from([0.5])), null);
    assert.equal(toLabel16(Int32Array.from([70000])), null);
    assert.equal(toLabel16(Int32Array.from([-1, 40000])), null);
});

test('scorciatoie: lettera del layout di tastiera, non in campi di testo ne con modificatori', () => {
    const event = (key, extra) => ({ key, target: { tagName: 'CANVAS' }, ...extra });
    assert.equal(shortcutKey(event('N')), 'n');
    assert.equal(shortcutKey(event('c', { ctrlKey: true })), null);
    assert.equal(shortcutKey(event('p', { repeat: true })), null);
    assert.equal(shortcutKey(event('p', { target: { tagName: 'INPUT', type: 'text' } })), null);
    assert.equal(shortcutKey(event('v', { target: { tagName: 'INPUT', type: 'checkbox' } })), 'v');
});

test('cache dei volumi: pesa la memoria decodificata (almeno 16 bit per voxel) e scarta i meno recenti', () => {
    assert.equal(decodedBytes(new Float32Array(10)), 40);
    assert.equal(decodedBytes(new Uint8Array(10)), 20); // copia a 16 bit delle etichette
    const cache = new Map([['a', { size: 40 }], ['b', { size: 0 }], ['c', { size: 50 }], ['d', { size: 30 }]]);
    trimLru(cache, 100, 'd');
    assert.deepEqual([...cache.keys()], ['b', 'c', 'd']); // 'b' e' ancora in download: non libera nulla
    trimLru(cache, 10, 'c');
    assert.deepEqual([...cache.keys()], ['b', 'c']); // quello appena chiesto resta anche se supera il tetto
});

test('segmentazione int32 che NiiVue carica come Float64: convertita a 16 bit (riempimento e contorno)', () => {
    const got = toLabel16(Float64Array.from([0, 2, 41, 2035]));
    assert.ok(got instanceof Int16Array);
    assert.deepEqual([...got], [0, 2, 41, 2035]);
});

test('strati richiesti: uno strato mancante in B torna in C, al suo posto e con le sue impostazioni', () => {
    const at = (sub) => ({ sub, ses: null });
    const t1 = (n) => layer(`t${n}`, `sub-${n}/anat`, `sub-${n}_T1w.nii.gz`);
    const mask = (n) => layer(`m${n}`, `derivatives/x/sub-${n}/anat`, `sub-${n}_mask.nii.gz`);
    const flair = (n) => layer(`f${n}`, `sub-${n}/anat`, `sub-${n}_FLAIR.nii.gz`);
    const b = switchLayers([t1('A'), { ...mask('A'), state: { colormap: 'red' } }, flair('A')], [], at('sub-A'),
        at('sub-B'), [t1('B'), flair('B')]);
    assert.deepEqual(b.kept.map((k) => k.id), ['tB', 'fB']);
    assert.deepEqual(b.missing.map((m) => [m.name, m.index]), [['sub-A_mask.nii.gz', 1]]);
    const c = switchLayers([t1('B'), flair('B')], b.missing, at('sub-B'), at('sub-C'), [flair('C'), mask('C'), t1('C')]);
    assert.deepEqual(c.kept.map((k) => k.id), ['tC', 'mC', 'fC']);
    assert.deepEqual(c.kept[1].state, { colormap: 'red' });
    assert.deepEqual(c.missing, []);
});

test('strati richiesti: con 8 strati e uno in memoria, il nono resta fra i mancanti', () => {
    const at = (sub) => ({ sub, ses: null });
    const nth = (n, i) => layer(`${n}${i}`, `sub-${n}/anat`, `sub-${n}_run-${i}_T1w.nii.gz`);
    const present = Array.from({ length: MAX_LAYERS }, (_, i) => nth('B', i + 1));
    const lost = [{ ...nth('A', 9), from: at('sub-A'), index: 0 }];
    const c = switchLayers(present, lost, at('sub-B'), at('sub-C'),
        Array.from({ length: MAX_LAYERS + 1 }, (_, i) => nth('C', i + 1)));
    assert.equal(c.kept.length, MAX_LAYERS);
    assert.equal(c.missing.length, 1);
});

test('un volume che fa lanciare addVolume non entra fra gli strati e il ridisegno viene ripristinato', () => {
    const nv = {
        volumes: [],
        addVolume(v) {
            this.volumes.push(v);
            if (v === 'bad') {
                throw new Error('boom');
            }
        },
    };
    Object.setPrototypeOf(nv, { updateGLVolume: () => 'redraw' });
    const errors = [];
    const added = addVolumes(nv, ['a', 'bad', 'c'], (v) => ({ volume: v }), (entry) => errors.push(entry));
    assert.deepEqual(added.map((l) => l.volume), ['a', 'c']);
    assert.deepEqual([nv.volumes, errors], [['a', 'c'], ['bad']]);
    assert.equal(nv.updateGLVolume(), 'redraw');
});

test('frame 4D nell\'URL: andata e ritorno', () => {
    const state = { view: 3, at: null, layers: [{ colormap: 'gray', window: 1, level: 1, opacity: 1, kind: 'image',
        outline: false, visible: true, frame: 2 }] };
    const params = Object.fromEntries(compareRoute([A], state).split('?')[1].split('&').map((kv) => kv.split('=')));
    assert.deepEqual(parseViewState(params), state);
    assert.equal(parseViewState({ layers: 'gray,1,1,1,image,0,1,-3' }).layers[0].frame, undefined);
});

test('float con sfondo NaN: non convertito', () => {
    assert.equal(toLabel16(Float32Array.from([NaN, 1, 2])), null);
});

test('etichette int32 convertite su una copia: cache e copie precedenti restano coerenti', () => {
    const hdr = () => ({ datatypeCode: 8, numBitsPerVoxel: 32, scl_slope: 1, scl_inter: 0 });
    const cache = { img: Int32Array.from([0, 17, 2035]), hdr: hdr() };
    const imageCopy = sharedCopy(cache); // immagine di un altro pannello, fatta prima della conversione
    const labelCopy = sharedCopy(cache);
    asLabel16(labelCopy);
    assert.ok(labelCopy.img instanceof Int16Array);
    assert.equal(labelCopy.hdr.datatypeCode, 4);
    // la cache e la copia precedente non cambiano: img e hdr restano int32
    assert.ok(cache.img instanceof Int32Array);
    assert.equal(cache.hdr.datatypeCode, 8);
    assert.equal(cache.label16Done, undefined);
    assert.ok(imageCopy.img instanceof Int32Array);
    assert.equal(imageCopy.hdr.datatypeCode, 8);
});

test('asLabel16 con scala: uint8 e int16 convertiti, senza scala restano', () => {
    const scaled = { img: Uint8Array.from([0, 1, 3]), hdr: { datatypeCode: 2, numBitsPerVoxel: 8, scl_slope: 2, scl_inter: 1 } };
    asLabel16(scaled);
    assert.ok(scaled.img instanceof Int16Array);
    assert.deepEqual([...scaled.img], [1, 3, 7]); // i valori letti sono quelli scalati
    assert.deepEqual([scaled.hdr.scl_slope, scaled.hdr.scl_inter], [1, 0]);

    const plain = { img: Uint8Array.from([1]), hdr: { datatypeCode: 2, numBitsPerVoxel: 8, scl_slope: 1, scl_inter: 0 } };
    asLabel16(plain);
    assert.ok(plain.img instanceof Uint8Array);
    // scala non intera: il volume in cache (condiviso) resta com'e'; arrotonda la copia di shownVolume
    const frac = { img: Uint8Array.from([1]), hdr: { datatypeCode: 2, numBitsPerVoxel: 8, scl_slope: 0.5, scl_inter: 0 } };
    asLabel16(frac);
    assert.ok(frac.img instanceof Uint8Array);
    assert.equal(frac.hdr.scl_slope, 0.5);
});

test('stato dello strato per il cambio soggetto: la LUT scelta resta nell URL', () => {
    const lut = 'd'.repeat(24);
    const state = layerViewState({ colormap: 'gray', window: 1, level: 2, opacity: 0.5, kind: 'labels', outline: true, visible: true, frame: 1, lutItemId: lut });
    assert.equal(layerParam({ window: 1, level: 2, ...state }), `gray,1,2,0.5,labels,1,1,1,${lut}`);
    assert.equal(layerViewState({ colormap: 'gray', kind: 'image', opacity: 1, visible: true, outline: false, frame: 0 }).lutItemId, undefined);
});

test('sidecarCandidates: dal nome completo al solo suffisso, sub/ses prima', () => {
    assert.deepEqual(sidecarCandidates('sub-01_ses-02_space-MNI_desc-aseg_dseg.tsv'),
        ['sub-01_ses-02_space-MNI_desc-aseg_dseg.tsv', 'space-MNI_desc-aseg_dseg.tsv', 'desc-aseg_dseg.tsv', 'dseg.tsv']);
    assert.deepEqual(sidecarCandidates('sub-01_ses-02_desc-aseg_dseg.tsv'), ['sub-01_ses-02_desc-aseg_dseg.tsv', 'desc-aseg_dseg.tsv', 'dseg.tsv']);
    assert.deepEqual(sidecarCandidates('sub-01_dseg.tsv'), ['sub-01_dseg.tsv', 'dseg.tsv']);
    assert.deepEqual(sidecarCandidates('dseg.tsv'), ['dseg.tsv']);
});

test('URL: LUT scelta per strato, frame 0 se manca, id validi soltanto', () => {
    const lut = 'c'.repeat(24);
    const layer = { colormap: 'gray', window: 1, level: 2, opacity: 0.5, kind: 'labels', outline: false, visible: true, lutItemId: lut };
    assert.equal(layerParam(layer), `gray,1,2,0.5,labels,0,1,0,${lut}`);
    assert.equal(layerParam({ ...layer, lutItemId: undefined, frame: 2 }), 'gray,1,2,0.5,labels,0,1,2');
    assert.equal(parseViewState({ layers: `gray,1,2,0.5,labels,0,1,0,${lut}` }).layers[0].lutItemId, lut);
    assert.equal(parseViewState({ layers: 'gray,1,2,0.5,labels,0,1,0,nope' }).layers[0].lutItemId, undefined);
});

// P/N: si salta il soggetto senza i volumi mostrati e si dice quanti ne sono stati saltati
const iter = (items) => (async function* () { yield* items; }());

test('primo bersaglio accettato: si salta quello rifiutato e si conta', async () => {
    const targets = ['sub-01', 'sub-02', 'sub-03', 'sub-04'].map((sub) => ({ sub }));
    const withVolumes = new Set(['sub-03']);
    const seen = [];
    const take = async (t, skipped) => {
        seen.push([t.sub, skipped]);
        return withVolumes.has(t.sub);
    };
    const r = await firstAccepted(iter(targets), take, 50);
    assert.deepEqual(r.target, { sub: 'sub-03' });
    assert.equal(r.skipped, 2);
    assert.equal(r.capped, false);
    // ogni bersaglio e' chiesto una sola volta, con il conteggio dei saltati fino a lui
    assert.deepEqual(seen, [['sub-01', 0], ['sub-02', 1], ['sub-03', 2]]);
});

test('primo bersaglio accettato: nessuno, limite raggiunto, o una scelta non rifiutata', async () => {
    const targets = [{ sub: 'sub-01' }, { sub: 'sub-02' }, { sub: 'sub-03' }];
    const none = await firstAccepted(iter(targets), async () => false, 50);
    assert.deepEqual(none, { target: null, skipped: 3, capped: false, cancelled: false });
    const capped = await firstAccepted(iter(targets), async () => false, 2);
    assert.deepEqual(capped, { target: null, skipped: 2, capped: true, cancelled: false });
    // una scelta che non ritorna niente (undefined) e' accettata: solo false rifiuta
    const taken = await firstAccepted(iter(targets), () => undefined, 50);
    assert.deepEqual(taken.target, { sub: 'sub-01' });
    assert.equal(taken.skipped, 0);
});

test('primo bersaglio accettato: nessun candidato', async () => {
    const r = await firstAccepted(iter([]), async () => true, 50);
    assert.deepEqual(r, { target: null, skipped: 0, capped: false, cancelled: false });
});

test('scansione riprendibile: dopo il limite si riparte dal candidato successivo, senza perderne', async () => {
    const subs = ['sub-01', 'sub-02', 'sub-03', 'sub-04', 'sub-05'].map((sub) => ({ sub }));
    const targets = iter(subs);
    const take = async (t) => t.sub === 'sub-04';
    const first = await firstAccepted(targets, take, 2);
    assert.equal(first.capped, true);
    assert.equal(first.skipped, 2);
    const second = await firstAccepted(targets, take, 2);
    assert.deepEqual(second.target, { sub: 'sub-04' });
    assert.equal(second.skipped, 1); // sub-03 saltato in questa chiamata
});

test('scansione annullata: si ferma al bersaglio successivo senza navigare', async () => {
    const targets = iter([{ sub: 'sub-01' }, { sub: 'sub-02' }, { sub: 'sub-03' }]);
    const progress = { skipped: 0, cancelled: false };
    const take = async () => {
        progress.cancelled = true; // un secondo tasto durante la ricerca
        return false;
    };
    const r = await firstAccepted(targets, take, 50, progress);
    assert.deepEqual(r, { target: null, skipped: 1, capped: false, cancelled: true });
});

test('avviso dei saltati: singolare e plurale', () => {
    assert.equal(skippedNotice(1), 'Skipped 1 subject or session with none of the displayed volumes.');
    assert.equal(skippedNotice(4), 'Skipped 4 subjects or sessions with none of the displayed volumes.');
});

test('messaggio di uno strato non caricato: niente punteggiatura doppia', () => {
    assert.equal(loadFailedText({ status: 400, responseJSON: { message: 'Invalid item id (0).' } }),
        'Could not load a layer: Invalid item id (0).');
    assert.equal(loadFailedText({ status: 403 }), 'Could not load a layer: access denied.');
    assert.equal(loadFailedText({ message: 'Network down' }), 'Could not load a layer: Network down.');
    assert.equal(loadFailedText(undefined), 'Could not load a layer: request failed.');
});
