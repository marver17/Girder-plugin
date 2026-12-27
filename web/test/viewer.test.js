import assert from 'node:assert/strict';
import { test } from 'node:test';

import { isVolume, linkFor, loadError, readLink, viewerLink, wheelAction, allSubjects, dragZoom } from '../src/viewer.js';

const A = 'a'.repeat(24);
const B = 'b'.repeat(24);

const layer = (id) => ({ id, colormap: 'gray', window: 100, level: 50, opacity: 1, kind: 'image', outline: false,
    visible: true, frame: 0 });
const read = (route) => readLink(Object.fromEntries(new URLSearchParams(route.split('?')[1])));

test('il link porta solo id Girder', () => {
    assert.equal(viewerLink(A), `/nifti/compare?items=${A}`);
    assert.deepEqual(readLink({ items: `${A},nome,${B},${A}` }).panels[0].items, [A, B]);
    assert.deepEqual(readLink({}).panels, []);
});

test('un pannello: items=, stato compreso', () => {
    const route = linkFor([{ layers: [layer(A)] }], { view: 0, at: [1.23456, -2, 3] });
    assert.match(route, /^\/nifti\/compare\?items=/);
    const { panels, state, hasView } = read(route);
    assert.deepEqual(panels[0].items, [A]);
    assert.equal(panels[0].layers[0].window, 100);
    assert.deepEqual(state.at, [1.23, -2, 3]);
    assert.ok(hasView && state.view === 0);
});

test('piu pannelli: panels=, con le superfici', () => {
    const route = linkFor([{ layers: [layer(A)] }, { layers: [layer(B)] }], { view: 3, surfaces: [B] });
    assert.match(route, /panels=/);
    const { panels, state } = read(route);
    assert.deepEqual(panels.map((p) => p.items), [[A], [B]]);
    assert.deepEqual(state.surfaces, [B]);
});

test('riconosce i volumi', () => {
    assert.ok(isVolume('aseg.mgz') && isVolume('x.nii.gz'));
    assert.ok(!isVolume('report.html'));
});

test('errori leggibili: prima il messaggio del server', () => {
    assert.match(loadError({ status: 403, responseJSON: { message: 'Read access denied for item.' } }),
        /Read access denied for item\.$/);
    assert.match(loadError(new Error('HTTP 403')), /don’t have access/);
    assert.match(loadError(new Error('HTTP 500')), /HTTP 500/);
    assert.match(loadError(new Error('no NIfTI/MGZ file in the item')), /no NIfTI/);
});

test('rotella: zoom; con Shift fette; pinch del trackpad = zoom', () => {
    // rotella: fette; pinch (ctrlKey): zoom
    assert.deepEqual(wheelAction({ deltaY: -100 }), { slice: 1 });
    assert.deepEqual(wheelAction({ deltaY: 3, deltaMode: 1 }), { slice: -1 });
    assert.deepEqual(wheelAction({ deltaX: 100, shiftKey: true }), { slice: -1 });
    assert.ok(wheelAction({ deltaY: -5, ctrlKey: true }).zoom > 1);
    assert.ok(wheelAction({ deltaY: 5, ctrlKey: true }).zoom < 1);
    assert.equal(wheelAction({ deltaY: -10000, ctrlKey: true }).zoom, wheelAction({ deltaY: -120, ctrlKey: true }).zoom);
    assert.ok(dragZoom(-50) > 1 && dragZoom(50) < 1 && dragZoom(0) === 1);
    assert.equal(wheelAction({ deltaX: 100 }), null);
});

test('l\'avviso di altro soggetto li nomina tutti', () => {
    const said = 'sub-02 is another subject: the cursor follows';
    const panels = (subs) => subs.map((sub) => ({ sub }));
    assert.equal(allSubjects(said, panels(['sub-01', 'sub-02', 'sub-01'])), said);
    assert.equal(allSubjects(said, panels(['sub-01', 'sub-02', 'sub-03', 'sub-02'])),
        'sub-02 and sub-03 are other subjects: the cursor follows');
    assert.equal(allSubjects(null, panels(['sub-01', 'sub-02', 'sub-03'])), null);
});
