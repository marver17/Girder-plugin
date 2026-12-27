import assert from 'node:assert/strict';
import { test } from 'node:test';

import { checkLogo, removeLogo, uploadLogo } from '../src/api/logo.js';
import { fakeFetch, fakeStorage } from './fake.js';

const png = (size = 8, type = 'image/png') => {
    const bytes = new Uint8Array(size);
    bytes.set([0x89, 0x50, 0x4e, 0x47]);
    return new Blob([bytes], { type });
};

test('solo PNG o JPEG veri, al massimo 200 KB', async () => {
    assert.equal(await checkLogo(png()), '');
    assert.match(await checkLogo(png(8, 'image/svg+xml')), /PNG or JPEG/);
    assert.match(await checkLogo(new Blob(['<svg/>'], { type: 'image/png' })), /PNG or JPEG/);
    assert.match(await checkLogo(png(200 * 1024 + 1)), /200 KB/);
});

test('il logo sostituito si cancella (item) solo se sta nella cartella Logo', async () => {
    fakeStorage();
    const replies = (folderId) => [
        [200, { 'homepage.logo': 'logos' }], [200, { 'homepage.logo': 'old' }], [200, { _id: 'up' }],
        [200, { _id: 'new', itemId: 'ni' }], [200, true], [200, { itemId: 'i' }], [200, { folderId }], [200, {}],
    ];
    let calls = fakeFetch(...replies('logos'));
    assert.equal(await uploadLogo(png()), '');
    assert.equal(calls[3].url, '/api/v1/file/chunk?offset=0&uploadId=up');
    assert.ok(calls[3].body instanceof Blob);
    assert.deepEqual([calls.at(-1).method, calls.at(-1).url], ['DELETE', '/api/v1/item/i']);

    calls = fakeFetch(...replies('elsewhere'));
    await uploadLogo(png());
    assert.ok(!calls.some((c) => c.method === 'DELETE'));
});

test('rifiuto del server: si cancella il nuovo item e l errore risale; errore di rete: niente cancellazione', async () => {
    fakeStorage();
    const start = [[200, { 'homepage.logo': 'logos' }], [200, { 'homepage.logo': null }], [200, { _id: 'up' }],
        [200, { _id: 'new', itemId: 'ni' }]];
    let calls = fakeFetch(...start, [400, { message: 'Logo must be publicly readable' }], [200, {}]);
    await assert.rejects(uploadLogo(png()), (e) => e.status === 400);
    assert.deepEqual([calls.at(-1).method, calls.at(-1).url], ['DELETE', '/api/v1/item/ni']);

    calls = fakeFetch(...start, [502, { message: 'Bad gateway' }]);
    await assert.rejects(uploadLogo(png()), (e) => e.status === 502);
    assert.ok(!calls.some((c) => c.method === 'DELETE'));
});

test('Remove logo azzera l impostazione e cancella il file della cartella Logo', async () => {
    fakeStorage();
    const calls = fakeFetch([200, { 'homepage.logo': 'old' }], [200, true], [200, { 'homepage.logo': 'logos' }],
        [200, { itemId: 'i' }], [200, { folderId: 'logos' }], [200, {}]);
    assert.equal(await removeLogo(), '');
    assert.deepEqual(JSON.parse(new URLSearchParams(calls[1].body).get('list')), [{ key: 'homepage.logo', value: null }]);
    assert.deepEqual([calls.at(-1).method, calls.at(-1).url], ['DELETE', '/api/v1/item/i']);
});
