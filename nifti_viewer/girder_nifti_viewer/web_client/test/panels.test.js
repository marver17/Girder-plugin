// Test (node --test) della vista affiancata (`utils/panels.js`): formato `panels=`, modo del cursore, conversioni.
import test from 'node:test';
import assert from 'node:assert/strict';
import { compareRoute, parseViewState, voxelToMm } from '../utils/layers.js';
import {
    MAX_PANELS, MAX_PANEL_LAYERS, PANEL_CURSOR_WARNING, cursorMode, cursorTargets, fractionToMm, mmToFraction,
    panelsFromParams, panelsRoute, parsePanels, serializePanels, sessionWarning, subjectWarning, linkedPans, sharedFromPan, zoomPan, pickerPane, nextFrame,
} from '../utils/panels.js';

const id = (n) => n.toString(16).padStart(24, '0');
const near = (actual, expected, eps = 1e-9) => {
    assert.equal(actual.length, expected.length);
    actual.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) < eps, `${actual} != ${expected}`));
};

// Volumi sintetici: [affine 4x4 per righe, dims NIfTI [n, x, y, z]].
const VOLUMES = {
    identity: [[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], [3, 4, 5, 6]],
    anisotropic: [[[2, 0, 0, -10], [0, 0.5, 0, 20], [0, 0, 3, 5], [0, 0, 0, 1]], [3, 11, 21, 7]],
    flipped: [[[-1, 0, 0, 90], [0, -1, 0, 126], [0, 0, 1, -72], [0, 0, 0, 1]], [3, 91, 109, 91]],
    // ruotato di 30 gradi attorno a z, spaziatura 1 mm: l'asse dei voxel non coincide con quello anatomico
    oblique: [[[Math.cos(Math.PI / 6), -0.5, 0, 10], [0.5, Math.cos(Math.PI / 6), 0, -5], [0, 0, 1, 3], [0, 0, 0, 1]],
        [3, 40, 50, 30]],
};

test('mm -> frazione -> mm: andata e ritorno su volumi diversi', () => {
    for (const [affine, dims] of Object.values(VOLUMES)) {
        const span = dims.slice(1).map((n) => n - 1);
        for (const ijk of [[0, 0, 0], [1, 2, 3], span]) {
            const mm = voxelToMm(affine, ijk);
            near(fractionToMm(affine, dims, mmToFraction(affine, dims, mm)), mm, 1e-7);
        }
    }
    const [affine, dims] = VOLUMES.identity;
    near(mmToFraction(affine, dims, voxelToMm(affine, [1, 2, 3])), [1, 2, 3].map((v, a) => v / (dims[a + 1] - 1)));
});

test('assi invertiti: la frazione segue il lato anatomico, non l\'indice', () => {
    const [affine, dims] = VOLUMES.flipped;
    // voxel 0 e' il lato destro e anteriore (x e y piu' grandi): frazione 1 su x e y
    near(mmToFraction(affine, dims, voxelToMm(affine, [0, 0, 0])), [1, 1, 0]);
    near(mmToFraction(affine, dims, voxelToMm(affine, [90, 108, 90])), [0, 0, 1]);
});

test('LIA (FreeSurfer) contro RAS: stesso punto anatomico, niente specchio ne\' scambio di assi', () => {
    // conformato 256^3 LIA: i -> -x, j -> -z, k -> +y
    const lia = [[[-1, 0, 0, 128], [0, 0, 1, -128], [0, -1, 0, 128], [0, 0, 0, 1]], [3, 257, 257, 257]];
    const ras = [[[2, 0, 0, -128], [0, 2, 0, -128], [0, 0, 2, -128], [0, 0, 0, 1]], [3, 129, 129, 129]];
    const mm = [35.5, -15.5, -11.5]; // a destra del paziente
    const there = fractionToMm(...ras, mmToFraction(...lia, mm));
    near(there, mm, 1e-7);
    assert.ok(there[0] > 0, 'resta a destra');
});

test('stessa estensione con risoluzioni diverse: stessa frazione per lo stesso punto', () => {
    const coarse = [[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], [3, 11, 11, 11]];
    const fine = [[[0.5, 0, 0, 0], [0, 0.5, 0, 0], [0, 0, 0.5, 0], [0, 0, 0, 1]], [3, 21, 21, 21]];
    const mm = [5, 2.5, 7.5];
    near(mmToFraction(...coarse, mm), [0.5, 0.25, 0.75]);
    near(mmToFraction(...fine, mm), [0.5, 0.25, 0.75]);
    near(fractionToMm(...fine, [0.25, 0.25, 0.25]), [2.5, 2.5, 2.5]);
});

test('volume obliquo: 1 mm lungo x del mondo cambia solo la frazione x', () => {
    const [affine, dims] = VOLUMES.oblique;
    const centre = voxelToMm(affine, [10, 10, 10]);
    const f0 = mmToFraction(affine, dims, centre);
    const f1 = mmToFraction(affine, dims, [centre[0] + 1, centre[1], centre[2]]);
    assert.ok(f1[0] > f0[0]);
    near(f1.slice(1), f0.slice(1));
    near(fractionToMm(affine, dims, f1), [centre[0] + 1, centre[1], centre[2]], 1e-7);
});

test('volume con una sola fetta: frazione 0 senza divisione per zero', () => {
    const flat = [[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], [3, 4, 4, 1]];
    near(mmToFraction(...flat, [2, 2, 0]), [2 / 3, 2 / 3, 0]);
});

test('cursorMode: mm per un pannello, lo stesso soggetto o uno spazio di template; relativo con avviso altrimenti', () => {
    const p = (name, sub = null, ses = null) => ({ name, sub, ses });
    assert.deepEqual(cursorMode([]), { mode: 'mm', warning: null });
    assert.deepEqual(cursorMode([p('T1w.nii.gz', 'sub-01')]), { mode: 'mm', warning: null });
    assert.deepEqual(cursorMode([p('T1w.nii.gz', 'sub-01'), p('FLAIR.nii.gz', 'sub-01')]), { mode: 'mm', warning: null });
    // soggetti diversi, spazio nativo: relativo, con il nome del soggetto dell'altro pannello
    assert.deepEqual(cursorMode([p('sub-01_T1w.nii.gz', 'sub-01'), p('sub-02_T1w.nii.gz', 'sub-02')]),
        { mode: 'relative', warning: subjectWarning('sub-02') });
    assert.match(subjectWarning('sub-02'), /^sub-02 is another subject: /);
    // soggetti diversi nello stesso spazio di template: mm
    const mni = 'MNI152NLin2009cAsym';
    assert.deepEqual(cursorMode([p(`sub-01_space-${mni}_T1w.nii.gz`, 'sub-01'), p(`sub-02_space-${mni}_T1w.nii.gz`, 'sub-02')]),
        { mode: 'mm', warning: null });
    assert.deepEqual(cursorMode([p('a_space-MNI_T1w.nii.gz'), p('b_space-MNI_T1w.nii.gz')]), { mode: 'mm', warning: null });
    // spazi del singolo soggetto (non template), o template diversi: relativo
    assert.equal(cursorMode([p('sub-01_space-T1w_a.nii', 'sub-01'), p('sub-02_space-T1w_b.nii', 'sub-02')]).mode, 'relative');
    assert.equal(cursorMode([p('sub-01_space-orig_a.nii', 'sub-01'), p('sub-02_space-orig_b.nii', 'sub-02')]).mode, 'relative');
    assert.equal(cursorMode([p('a_space-MNI152NLin6Asym_T1w.nii', 'sub-01'), p('b_space-fsaverage_T1w.nii', 'sub-02')]).mode, 'relative');
    // soggetto ignoto: relativo con l'avviso generico
    assert.deepEqual(cursorMode([p('a_T1w.nii.gz'), p('b_T1w.nii.gz')]), { mode: 'relative', warning: PANEL_CURSOR_WARNING });
    // stesso soggetto, sessioni diverse: resta mm, con l'avviso di sessione
    assert.deepEqual(cursorMode([p('sub-01_ses-01_T1w.nii', 'sub-01', 'ses-01'), p('sub-01_ses-02_T1w.nii', 'sub-01', 'ses-02')]),
        { mode: 'mm', warning: sessionWarning('sub-01') });
    assert.match(sessionWarning('sub-01'), /^Panels show different sessions of sub-01: the cursor uses scanner mm/);
    assert.deepEqual(cursorMode([p('sub-01_ses-01_T1w.nii', 'sub-01', 'ses-01'), p('sub-01_ses-01_FLAIR.nii', 'sub-01', 'ses-01')]),
        { mode: 'mm', warning: null });
    assert.equal(PANEL_CURSOR_WARNING.startsWith('Cannot verify that panels show the same subject'), true);
});

const LAYER = { colormap: 'gray', window: 255, level: 127.5, opacity: 1, kind: 'image', outline: false, visible: true };
const FULL = [
    { items: [id(1), id(2)], layers: [LAYER, { colormap: 'hot', window: 254, level: 128, opacity: 0.4, kind: 'labels', outline: true, visible: false, frame: 2 }] },
    { items: [id(3)], layers: [{ outline: false, visible: true, colormap: 'viridis' }] },
];

test('panels=: round trip serializzazione -> parse', () => {
    const text = serializePanels(FULL);
    assert.deepEqual(parsePanels(text), FULL);
    assert.equal(serializePanels(parsePanels(text)), text);
});

test('panels=: id non validi e duplicati scartati, con i loro strati', () => {
    const text = `zz,${id(1)},${id(1)},${id(2)}:gray,,,,,0,1~hot,,,,,1,1~cool,,,,,0,1~warm,,,,,0,0`;
    assert.deepEqual(parsePanels(text), [{
        items: [id(1), id(2)],
        layers: [{ colormap: 'hot', outline: true, visible: true }, { colormap: 'warm', outline: false, visible: false }],
    }]);
});

test('panels=: oltre 4 pannelli si tronca, oltre 16 strati in totale si tronca', () => {
    const five = Array.from({ length: 5 }, (_, i) => id(i + 1)).join('|');
    assert.equal(parsePanels(five).length, MAX_PANELS);
    const ids = (from) => Array.from({ length: 8 }, (_, i) => id(from + i)).join(',');
    const text = [ids(1), ids(20), ids(40)].join('|');
    const got = parsePanels(text);
    assert.equal(got.reduce((n, p) => n + p.items.length, 0), MAX_PANEL_LAYERS);
    assert.equal(got.length, 2);
    // un pannello da 10 id resta a 8 (come MAX_LAYERS)
    assert.equal(parsePanels(Array.from({ length: 10 }, (_, i) => id(i + 1)).join(','))[0].items.length, 8);
});

test('panels=: pannelli senza id validi spariscono; valori spazzatura non rompono il parse', () => {
    assert.deepEqual(parsePanels(''), []);
    assert.deepEqual(parsePanels('|||'), []);
    assert.deepEqual(parsePanels(`nope:<b>|${id(9)}:evil,-1,a,7,<b>,0,1`), [{
        items: [id(9)], layers: [{ outline: false, visible: true }],
    }]);
});

test('panelsFromParams: senza panels= il link e\' un pannello unico come oggi', () => {
    assert.deepEqual(panelsFromParams({}), []);
    const state = { view: 0, at: null, layers: [{ colormap: 'hot', outline: false, visible: true, window: 10, level: 5 }] };
    const params = Object.fromEntries(compareRoute([id(7)], state).split('?')[1].split('&').map((kv) => kv.split('=')));
    assert.deepEqual(panelsFromParams(params), [{ items: [id(7)], layers: [{ ...state.layers[0] }] }]);
    // id non validi scartati con il loro strato, come nel confronto
    assert.deepEqual(panelsFromParams({ items: `bad,${id(1)}`, layers: 'gray~hot' }), [
        { items: [id(1)], layers: [{ colormap: 'hot', outline: false, visible: true }] },
    ]);
});

test('panelsFromParams: panels= presente comanda, anche se non valido', () => {
    assert.deepEqual(panelsFromParams({ panels: 'zz:', items: id(1) }), []);
    assert.deepEqual(panelsFromParams({ panels: serializePanels(FULL), items: id(9) }), FULL);
});

/** Parametri di una route (`nifti/compare?a=b&c=d`), come li legge il router. */
const paramsOf = (route) => Object.fromEntries(route.split('?')[1].split('&').map((kv) => kv.split('=')));

test('panelsRoute: i pannelli e view/at tornano dal link', () => {
    const route = panelsRoute(FULL, { view: 0, at: [1.5, -2, 3] });
    assert.ok(route.startsWith('nifti/compare?panels='), route);
    const params = paramsOf(route);
    assert.deepEqual(panelsFromParams(params), FULL);
    const state = parseViewState(params);
    assert.equal(state.view, 0);
    assert.deepEqual(state.at, [1.5, -2, 3]);
    // senza view e at: solo i pannelli
    assert.equal(panelsRoute(FULL, { view: null, at: null }), `nifti/compare?panels=${serializePanels(FULL)}`);
});

test('cursorTargets: stesso mm per gli altri pannelli, nessuno per la sorgente o per un pannello vuoto', () => {
    const [a, b] = [VOLUMES.identity, VOLUMES.anisotropic].map(([affine, dims]) => ({ affine, dims }));
    const mm = [4, 5, 6];
    assert.deepEqual(cursorTargets('mm', 0, mm, [a, b, null]), [null, mm, null]);
    assert.deepEqual(cursorTargets('mm', 1, mm, [a, b, null]), [mm, null, null]);
    assert.deepEqual(cursorTargets('mm', 0, mm, [null, b]), [null, null]);
});

test('cursorTargets relative: affine degenere sul volume sorgente non portano il mirino a NaN', () => {
    const singular = { affine: [[0, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dims: [3, 4, 5, 6] };
    const other = { affine: VOLUMES.identity[0], dims: VOLUMES.identity[1] };
    assert.deepEqual(cursorTargets('relative', 0, [1, 2, 3], [singular, other]), [null, null]);
    assert.equal(fractionToMm(VOLUMES.identity[0], VOLUMES.identity[1], [NaN, 0, 0]), null);
});

test('cursorTargets relative: stessa frazione del volume, riportata sul volume dell\'altro pannello', () => {
    const [aff1, dims1] = VOLUMES.identity;
    const [aff2, dims2] = VOLUMES.anisotropic;
    const bases = [{ affine: aff1, dims: dims1 }, { affine: aff2, dims: dims2 }];
    // voxel [1,2,3] del primo: frazione [1/3, 2/4, 3/5]; sul secondo (span 10, 20, 6) il punto e' [10/3, 10, 3.6] voxel
    const mm = voxelToMm(aff1, [1, 2, 3]);
    const [, onSecond] = cursorTargets('relative', 0, mm, bases);
    near(onSecond, [2 * (10 / 3) - 10, 0.5 * 10 + 20, 3 * 3.6 + 5], 1e-9);
    // e il ritorno riporta il punto di partenza
    const [, back] = cursorTargets('relative', 0, onSecond, [bases[1], bases[0]]);
    near(back, mm, 1e-7);
});

test('linkedPans: stessi pixel per mm e stesso centro in mm; sharedFromPan inverte', () => {
    const geoms = [{ ppm: 2, center: [0, 10, 0] }, null, { ppm: 4, center: [5, 0, -5] }];
    // senza zoom ne' spostamento il primo pannello resta quello di NiiVue
    const [a, empty, b] = linkedPans(geoms, { zoom: 1, offset: [0, 0, 0] }, 'mm');
    assert.equal(empty, null);
    assert.deepEqual(a, [0, 0, 0, 1]);
    assert.equal(b[3] * geoms[2].ppm, a[3] * geoms[0].ppm);
    const centre = (g, pan) => [0, 1, 2].map((i) => (g.center[i] - pan[i]) / pan[3]);
    assert.deepEqual(centre(geoms[2], b), centre(geoms[0], a));
    // relativo: ognuno il proprio centro
    const rel = linkedPans(geoms, { zoom: 1, offset: [0, 0, 0] }, 'relative');
    assert.deepEqual(centre(geoms[2], rel[2]), geoms[2].center);
    const shared = { zoom: 3, offset: [1, -2, 4] };
    for (const mode of ['mm', 'relative']) {
        const back = sharedFromPan(geoms, 2, linkedPans(geoms, shared, mode)[2], mode);
        near([back.zoom, ...back.offset], [shared.zoom, ...shared.offset], 1e-9);
    }
});

test('panelsRoute: le superfici accese stanno nel link, anche se nessuna', () => {
    assert.ok(panelsRoute(FULL, { view: null, at: null, surfaces: [] }).endsWith('&surfaces='));
    assert.deepEqual(parseViewState(paramsOf(panelsRoute(FULL, { view: 3, at: null, surfaces: [id(5)] }))).surfaces, [id(5)]);
});

test('zoom da un pannello con ppm diverso: lo zoom comune cresce dello stesso fattore', () => {
    const geoms = [{ ppm: 4, center: [5, 0, -5] }, { ppm: 2, center: [0, 10, 0] }];
    const shared = { zoom: 0.5, offset: [0, 0, 0] };
    const mm = [3, -4, 8];
    for (const source of [0, 1]) {
        const pan = linkedPans(geoms, shared, 'mm')[source];
        const after = sharedFromPan(geoms, source, zoomPan(pan, 1.2, mm), 'mm');
        near([after.zoom], [0.6], 1e-9);
    }
});

test('pickerPane: si ricrea solo se nessun pannello ha piu\' il soggetto attuale', () => {
    const a = { sub: 'sub-a', ses: 'ses-1', root: 'r' };
    const b = { sub: 'sub-b', ses: 'ses-1', root: 'r' };
    assert.equal(pickerPane([a, b], a), null);
    assert.equal(pickerPane([b], a), 0);
    assert.equal(pickerPane([{}, b], undefined), 1);
    assert.equal(pickerPane([{ sub: null, root: 'r' }], a), null);
});

test('nextFrame: senza fotogrammi (finestra nascosta) parte lo stesso, una volta sola', async () => {
    let runs = 0;
    let frame;
    const fake = { raf: (f) => { frame = f; return 1; }, caf: () => {}, delay: 1 };
    nextFrame(() => runs++, fake);
    await new Promise((resolve) => setTimeout(resolve, 20));
    frame(); // il fotogramma arriva in ritardo
    assert.equal(runs, 1);
    nextFrame(() => runs++, fake)();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(runs, 1);
});
