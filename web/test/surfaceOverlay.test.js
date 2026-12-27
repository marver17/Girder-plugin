import assert from 'node:assert/strict';
import { test } from 'node:test';

import { annotLayer, findOverlays, mapLayer, overlayName, readAnnot, readCurv } from '../src/surfaceOverlay.js';

const ints = (...values) => {
    const view = new DataView(new ArrayBuffer(4 * values.length));
    values.forEach((v, i) => view.setInt32(4 * i, v));
    return [...new Uint8Array(view.buffer)];
};
const curv = (values) => {
    const view = new DataView(new ArrayBuffer(15 + 4 * values.length));
    [255, 255, 255].forEach((v, i) => view.setUint8(i, v));
    [values.length, 0, 1].forEach((v, i) => view.setInt32(3 + 4 * i, v));
    values.forEach((v, i) => view.setFloat32(15 + 4 * i, v));
    return view.buffer;
};
const entry = (i, name, [r, g, b]) => [...ints(i, name.length + 1), ...Buffer.from(`${name}\0`), ...ints(r, g, b, 0)];
const annot = (values) => new Uint8Array([
    ...ints(values.length, ...values.flatMap((v, i) => [i, v]), 1, -2, 2, 0, 2),
    ...entry(0, 'unknown', [25, 5, 25]), ...entry(1, 'precentral', [60, 20, 220]),
]).buffer;

test('nome senza emisfero; altri file ignorati', () => {
    assert.equal(overlayName('lh.thickness'), 'thickness');
    assert.equal(overlayName('rh.aparc.a2009s.annot'), 'aparc.a2009s.annot');
    assert.equal(overlayName('lh.white'), null);
    assert.equal(overlayName('aseg.annot'), null);
});

test('curv: magic e numero di vertici', () => {
    assert.deepEqual([...readCurv(curv([1.5, -1]), 2)], [1.5, -1]);
    assert.throws(() => readCurv(curv([1.5, -1]), 3), /vertex count/);
    assert.throws(() => readCurv(new ArrayBuffer(20), 2), /not a FreeSurfer/);
});

test('annot: parcelle dalla LUT del file', () => {
    const red = 60 + (20 << 8) + (220 << 16);
    const read = readAnnot(annot([red, 0, 12345]), 3);
    assert.deepEqual([...read.index], [1, -1, -1]);
    assert.equal(read.table[1].name, 'precentral');
    assert.throws(() => readAnnot(annot([red]), 3), /vertex count/);
    assert.throws(() => readAnnot(new Uint8Array(ints(1, 0, 0)).buffer, 1), /truncated/);
    const layer = annotLayer(read);
    assert.deepEqual([...layer.values], [2, 0, 0]);
    assert.deepEqual([...layer.colormapLabel.lut.slice(8, 12)], [60, 20, 220, 255]);
});

test('mappe: soglia e saturazione; la divergente non nasconde', () => {
    assert.deepEqual([...mapLayer([0, 1, 4, 9], { colormap: 'heat', min: 1, max: 4 }).values], [0, 1, 255, 255]);
    assert.deepEqual([...mapLayer([-9, 0, 9], { colormap: 'blue-red', min: -0.5, max: 0.5 }).values], [1, 128, 255]);
});

test('ricerca: mappe in surf, annot in label', async () => {
    const items = { surf: ['lh.thickness', 'lh.white', 'lh.x.annot'], label: ['lh.aparc.annot', 'lh.curv'] };
    const get = async (url, data) => {
        if (url === 'item/s1') return { folderId: 'surf' };
        if (url === 'folder/surf') return { parentId: 'recon' };
        if (url === 'folder') return [{ _id: 'label' }];
        return items[data.folderId].map((name) => ({ _id: name, name }));
    };
    const found = await findOverlays([{ id: 's1', path: 'r/surf' }], get);
    assert.deepEqual(found.map((o) => o.file), ['lh.aparc.annot', 'lh.thickness']);
});
