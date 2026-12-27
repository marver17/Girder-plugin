import assert from 'node:assert/strict';
import { test } from 'node:test';

import { fromHex, is3dOnly, sortSurfaces, toHex, withExtraSurfaces, surfaceSections } from '../src/surfaces.js';

test('aggiunge le superfici extra della cartella surf, in ordine', async () => {
    const calls = [];
    const get = async (url) => {
        calls.push(url);
        if (url === 'item/p') return { folderId: 'f' };
        return ['rh.inflated', 'lh.inflated', 'lh.pial', 'lh.sphere', 'lh.thickness']
            .map((name) => ({ _id: name, name }));
    };
    const found = [{ id: 'p', name: 'lh.pial', path: 'd/surf' }, { id: 'w', name: 'lh.white', path: 'd/surf' }];
    const all = await withExtraSurfaces(found, get);
    assert.deepEqual(all.map((s) => s.name), ['lh.white', 'lh.pial', 'lh.inflated', 'rh.inflated']);
    assert.equal(calls.length, 2);
    assert.deepEqual(await withExtraSurfaces([], get), []);
    assert.deepEqual(sortSurfaces([]), []);
});

test('colori e superfici solo 3D', () => {
    assert.equal(toHex([255, 0, 16]), '#ff0010');
    assert.deepEqual(fromHex('#ff0010'), [255, 0, 16]);
    assert.ok(is3dOnly('rh.inflated') && !is3dOnly('rh.pial'));
});

test('una riga per tipo con i due lati, inflated e altre a parte', () => {
    const list = ['rh.orig', 'lh.inflated', 'rh.pial', 'lh.pial', 'lh.white']
        .map((name) => ({ id: name, name, path: 'p/surf' }));
    assert.deepEqual(surfaceSections(list).map((s) => [s.key, s.rows.map((r) => `${r.kind}:${r.sides.length}`)]),
        [['main', ['white:1', 'pial:2']], ['inflated', ['inflated:1']], ['other', ['orig:1']]]);
});
