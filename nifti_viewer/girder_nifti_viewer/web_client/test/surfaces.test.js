// Test (node --test) di utils/surfaces.js e delle parti URL/renderer di utils/layers.js per le superfici.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
    MAX_SURFACE_BYTES, SURFACE_COLORS, assertSurfaceSize, canShowSurfaces, centerRas, hideFooterCras, inSession,
    isAxisAligned, isSurface, readSurfaceHeader, surfaceFolderOf, surfacePlan, surfacesOfBase,
} from '../utils/surfaces.js';
import {
    compareRoute, isSoftwareRenderer, parseViewState, surfacesForUrl,
} from '../utils/layers.js';

const A = 'a'.repeat(24);
const B = 'b'.repeat(24);
const LIA = [[-1, 0, 0, 128], [0, 0, 1, -128], [0, -1, 0, 128], [0, 0, 0, 1]];

/** File FreeSurfer sintetico: magic, commento, "\n\n", nv e nf big endian, coordinate, triangoli, marker, footer. */
function surfaceFile({ nv = 3, faces = [[0, 1, 2]], footer = '' } = {}) {
    const head = [0xff, 0xff, 0xfe, ...new TextEncoder().encode('created by test'), 10, 10];
    const bytes = new Uint8Array(head.length + 8 + 12 * nv + 12 * faces.length + 4 + footer.length);
    const view = new DataView(bytes.buffer);
    bytes.set(head, 0);
    let at = head.length;
    view.setUint32(at, nv);
    view.setUint32(at + 4, faces.length);
    at += 8 + 12 * nv;
    for (const face of faces) {
        for (const v of face) {
            view.setUint32(at, v);
            at += 4;
        }
    }
    view.setUint32(at, 20);
    bytes.set(new TextEncoder().encode(footer), at + 4);
    return bytes.buffer;
}

test('riconoscimento: lh/rh white e pial nella cartella surf di una derivata', () => {
    assert.equal(isSurface('lh.white', 'derivatives/recon-all/sub-mni/surf'), true);
    assert.equal(isSurface('rh.pial', 'derivatives/recon-all/sub-mni_ses-1/surf'), true);
    assert.equal(isSurface('lh.white', 'sub-mni/surf'), false); // non e' una derivata
    assert.equal(isSurface('lh.white', 'derivatives/recon-all/sub-mni/mri'), false);
    assert.equal(isSurface('lh.thickness', 'derivatives/recon-all/sub-mni/surf'), false);
    assert.equal(isSurface('lh.white.gz', 'derivatives/recon-all/sub-mni/surf'), false);
    assert.equal(isSurface('T1.mgz', 'derivatives/recon-all/sub-mni/mri'), false);
});

test('stessa sessione BIDS: superfici di altri soggetti o sessioni escluse', () => {
    assert.equal(inSession('derivatives/recon-all/sub-mni/surf', { sub: 'sub-mni', ses: null }), true);
    assert.equal(inSession('derivatives/recon-all/sub-mni/surf', { sub: 'sub-mni', ses: 'ses-1' }), false);
    assert.equal(inSession('derivatives/x/sub-a/ses-1/surf', { sub: 'sub-a', ses: 'ses-1' }), true);
    assert.equal(inSession('derivatives/x/sub-a_ses-1/surf', { sub: 'sub-a', ses: 'ses-1' }), true);
    assert.equal(inSession('derivatives/x/sub-b/surf', { sub: 'sub-a', ses: null }), false);
    assert.equal(inSession('derivatives/x/surf', { sub: null, ses: null }), false);
});

test('buffer: magic, commento, lunghezze e indici', () => {
    const ok = readSurfaceHeader(surfaceFile());
    assert.deepEqual({ nv: ok.nv, nf: ok.nf, hasCras: ok.hasCras }, { nv: 3, nf: 1, hasCras: false });
    assert.equal(readSurfaceHeader(surfaceFile({ footer: 'volume = 256 256 256\ncras = 1.5 -2 3\n' })).hasCras, true);
    assert.equal(readSurfaceHeader(surfaceFile({ footer: 'cras=0 0 0' })).hasCras, true);
    // non e' una superficie: un volume o un file testuale
    assert.throws(() => readSurfaceHeader(new TextEncoder().encode('nifti!').buffer), /magic/);
    assert.throws(() => readSurfaceHeader(new ArrayBuffer(0)), /magic/);
    // troncato: le lunghezze dichiarate non ci stanno
    assert.throws(() => readSurfaceHeader(surfaceFile().slice(0, 30)), /truncated|do not match/);
    assert.throws(() => readSurfaceHeader(surfaceFile({ nv: 0, faces: [] })), /do not match/);
    // triangolo che punta a un vertice inesistente
    assert.throws(() => readSurfaceHeader(surfaceFile({ faces: [[0, 1, 3]] })), /range/);
});

test('allineamento agli assi: permutazioni con segno e scala sì, obliquo no', () => {
    assert.equal(isAxisAligned(LIA), true);
    assert.equal(isAxisAligned([[0, 0, 2, 0], [2, 0, 0, 0], [0, -2, 0, 0], [0, 0, 0, 1]]), true);
    assert.equal(isAxisAligned([[1, 0.2, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]), false);
    assert.equal(isAxisAligned([[0.7, -0.7, 0, 0], [0.7, 0.7, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]), false);
    assert.equal(isAxisAligned([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]]), false); // singolare
    // sotto la tolleranza e' zero
    assert.equal(isAxisAligned([[1, 1e-5, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]), true);
});

test('c_ras: voxel centrale della base', () => {
    const affine = [[-1, 0, 0, 133], [0, 0, 1, -125], [0, -1, 0, 140], [0, 0, 0, 1]];
    assert.deepEqual(centerRas(affine, [3, 256, 256, 256]), [5, 3, 12]);
    assert.deepEqual(centerRas(LIA, [3, 256, 256, 256]), [0, 0, 0]);
});

test('superfici solo sopra il T1.mgz allineato', () => {
    assert.equal(canShowSurfaces('T1.mgz', LIA), true);
    assert.equal(canShowSurfaces('T1.mgz', [[1, 0.2, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]), false);
    assert.equal(canShowSurfaces('brainmask.mgz', LIA), true);
    assert.equal(canShowSurfaces('wm.mgz', LIA), true);
    assert.equal(canShowSurfaces('aseg.mgz', LIA), false); // etichette, non anatomia
    assert.equal(canShowSurfaces('sub-01_T1w.nii.gz', LIA), false);
});

test('colori come freeview: white gialla, pial rossa', () => {
    assert.deepEqual(SURFACE_COLORS.white, [255, 255, 0]);
    assert.deepEqual(SURFACE_COLORS.pial, [255, 0, 0]);
});

test('URL: superfici accese (anche nessuna) e loro lettura', () => {
    const route = compareRoute([A], { view: 3, layers: [], surfaces: [B] });
    assert.equal(route, `nifti/compare?items=${A}&view=3&layers=&surfaces=${B}`);
    assert.equal(compareRoute([A], { view: 3, layers: [], surfaces: [] }), `nifti/compare?items=${A}&view=3&layers=&surfaces=`);
    // senza il parametro resta il default (null/assente), non "tutte spente"
    assert.equal(compareRoute([A], { view: 3, layers: [] }).includes('surfaces'), false);
    assert.deepEqual(parseViewState({ surfaces: `${A},bad,${B}` }).surfaces, [A, B]);
    assert.deepEqual(parseViewState({ surfaces: '' }).surfaces, []);
    assert.equal('surfaces' in parseViewState({}), false);
    const state = { view: 0, at: null, layers: [], surfaces: [A] };
    const params = Object.fromEntries(compareRoute([A], state).split('?')[1].split('&').map((kv) => kv.split('=')));
    assert.deepEqual(parseViewState(params), state);
});

test('renderer software: SwiftShader e llvmpipe si riconoscono, la GPU no', () => {
    assert.equal(isSoftwareRenderer('Google SwiftShader'), true);
    assert.equal(isSoftwareRenderer('llvmpipe (LLVM 15.0.7, 256 bits)'), true);
    assert.equal(isSoftwareRenderer('ANGLE (NVIDIA, NVIDIA GeForce RTX 3080)'), false);
    assert.equal(isSoftwareRenderer(undefined), false);
});

test('base: la cartella <recon>/surf della base, mai altre pipeline o varianti', () => {
    assert.equal(surfaceFolderOf('derivatives/recon-all/sub-a/mri'), 'derivatives/recon-all/sub-a/surf');
    assert.equal(surfaceFolderOf('derivatives/recon-all-x/sub-a/mri'), 'derivatives/recon-all-x/sub-a/surf');
    assert.equal(surfaceFolderOf('derivatives/recon-all/sub-a'), null);
    assert.equal(surfaceFolderOf('mri'), null);
    assert.equal(surfaceFolderOf(null), null);
    const list = [
        { id: 'w1', name: 'lh.white', path: 'derivatives/recon-all/sub-a/surf' },
        { id: 'w2', name: 'lh.white', path: 'derivatives/recon-all-x/sub-a/surf' },
        { id: 'p1', name: 'rh.pial', path: 'derivatives/recon-all/sub-a/surf' },
        { id: 'l1', name: 'lh.white', path: 'derivatives/freesurfer/sub-a.long/surf' },
    ];
    assert.deepEqual(surfacesOfBase(list, 'derivatives/recon-all/sub-a/mri').map((s) => s.id), ['w1', 'p1']);
    assert.deepEqual(surfacesOfBase(list, 'derivatives/recon-all-x/sub-a/mri').map((s) => s.id), ['w2']);
    assert.deepEqual(surfacesOfBase(list, 'derivatives/recon-all/sub-a'), []);
});

test('footer con valid = 0 e copia senza cras', () => {
    assert.equal(readSurfaceHeader(surfaceFile({ footer: 'valid = 0  # volume info valid\ncras = 1 2 3\n' })).hasCras,
        false);
    assert.equal(readSurfaceHeader(surfaceFile({ footer: 'valid = 1\ncras = 1 2 3\n' })).hasCras, true);
    const original = surfaceFile({ footer: 'valid = 0\ncras = 1 2 3\n' });
    const hidden = hideFooterCras(original);
    assert.equal(hidden.byteLength, original.byteLength);
    assert.equal(new TextDecoder().decode(hidden).includes('cras'), false);
    assert.equal(new TextDecoder().decode(hidden).includes('xras = 1 2 3'), true);
    assert.equal(new TextDecoder().decode(original).includes('cras = 1 2 3'), true); // l'originale non cambia
    assert.deepEqual(readSurfaceHeader(hidden).nv, 3);
});

test('tetto di 200 MB prima del download', () => {
    assert.equal(MAX_SURFACE_BYTES, 200 * 1024 * 1024);
    assert.doesNotThrow(() => assertSurfaceSize(MAX_SURFACE_BYTES));
    assert.throws(() => assertSurfaceSize(MAX_SURFACE_BYTES + 1), /200 MB/);
});

test('URL: quali superfici scrivere, senza perdere il link se la ricerca non le trova', () => {
    assert.equal(surfacesForUrl({ found: false, visible: [], fromLink: undefined, software: false }), undefined);
    assert.deepEqual(surfacesForUrl({ found: false, visible: [], fromLink: [A], software: false }), [A]);
    assert.deepEqual(surfacesForUrl({ found: true, visible: [A], fromLink: [], software: false }), [A]);
    // GPU: tutte spente si scrive vuoto (esplicito); software: non si scrive vuoto
    assert.deepEqual(surfacesForUrl({ found: true, visible: [], fromLink: undefined, software: false }), []);
    assert.equal(surfacesForUrl({ found: true, visible: [], fromLink: undefined, software: true }), undefined);
    assert.equal(surfacesForUrl({ found: false, visible: [], fromLink: [], software: true }), undefined);
    assert.deepEqual(surfacesForUrl({ found: true, visible: [B], fromLink: undefined, software: true }), [B]);
});

test('superfici come freeview: col cras su qualunque base, senza solo sulla propria ricostruzione', () => {
    // non ancora letta: si carica anche su una base qualsiasi (il cras si scopre leggendo il file)
    assert.deepEqual(surfacePlan({ visible: true }, false, 'b1'), { show: true, load: true, visible: false });
    // col cras: non dipende dalla base, niente ricarica al cambio di base
    const cras = { visible: true, hasCras: true, mesh: {}, baseId: 'b1' };
    assert.deepEqual(surfacePlan(cras, false, 'b2'), { show: true, load: false, visible: true });
    // senza cras: solo sulla propria base, e ricaricata se la base cambia
    const plain = { visible: true, hasCras: false, mesh: {}, baseId: 'b1' };
    assert.deepEqual(surfacePlan(plain, false, 'b2'), { show: false, load: false, visible: false });
    assert.deepEqual(surfacePlan(plain, true, 'b2'), { show: true, load: true, visible: false });
    assert.deepEqual(surfacePlan(plain, true, 'b1'), { show: true, load: false, visible: true });
    // spenta o in caricamento: niente nuovo download
    assert.equal(surfacePlan({ visible: false }, true, 'b1').load, false);
    assert.equal(surfacePlan({ visible: true, loading: true }, true, 'b1').load, false);
    // base obliqua: il contorno sarebbe spostato, niente superfici nemmeno col cras
    assert.deepEqual(surfacePlan(cras, true, 'b1', false), { show: false, load: false, visible: false });
});
