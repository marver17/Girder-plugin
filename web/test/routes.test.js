import assert from 'node:assert/strict';
import { test } from 'node:test';

import { errorText } from '../src/api/errors.js';
import { fetchCollections, PAGE_SIZE } from '../src/api/collections.js';
import { forgetRoute, rememberRoute, takeRoute } from '../src/returnTo.js';
import { ROUTES } from '../src/routes.js';
import { fakeFetch, fakeStorage } from './fake.js';

test('route di oggi presenti; senza login solo login e link delle email', () => {
    const paths = ROUTES.map((r) => r.path);
    for (const path of ['/folder/:id', '/item/:id', '/nifti/compare', '/nifti/review', '/bids_hive/qc']) {
        assert.ok(paths.includes(path), path);
    }
    assert.deepEqual(ROUTES.filter((r) => r.public).map((r) => r.path),
        ['/login', '/register', '/reset-password', '/useraccount/:id/token/:token', '/useraccount/:id/verification/:token']);
});

test('route da riaprire: si usa una volta sola', () => {
    const storage = fakeStorage();
    rememberRoute('/folder/9', storage);
    assert.equal(takeRoute(storage), '/folder/9');
    assert.equal(takeRoute(storage), null);
    rememberRoute('/item/1', storage);
    forgetRoute(storage);
    assert.equal(takeRoute(storage), null);
});

test('collezioni: pagina e "more"; testo degli errori', async () => {
    fakeStorage();
    const calls = fakeFetch([200, Array.from({ length: PAGE_SIZE + 1 }, (_, i) => ({ _id: String(i) }))]);
    const page = await fetchCollections(50);
    assert.equal(page.items.length, PAGE_SIZE);
    assert.equal(page.more, true);
    assert.match(calls[0].url, /limit=51&offset=50&sort=name/);
    assert.equal(errorText({ status: 403, responseJSON: { message: 'Read access denied.' } }), 'Read access denied.');
    assert.match(errorText({ status: 500 }), /HTTP 500/);
    assert.match(errorText({ status: 0 }), /reach Girder/);
});
