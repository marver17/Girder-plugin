import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createJob, findStaging, retryFailed, run, totals } from '../src/upload.js';
import { fakeFetch, fakeStorage } from './fake.js';

const blob = (text, extra = {}) => Object.assign(new Blob([text]), { lastModified: 0, ...extra });
const job = (files, extra = {}) => createJob({
    entries: Object.entries(files).map(([path, text]) => ({ path, size: text.length, file: blob(text) })),
    name: 'ds', destinationType: 'collection', destinationId: 'c', userId: 'u', ...extra,
});
const me = () => 'u';
const paths = (calls) => calls.map((c) => c.url.replace('/api/v1/', '').split('?')[0]);

test('blocchi, controllo finale e nessun nome di file negli URL', async () => {
    fakeStorage();
    const calls = fakeFetch([200, { _id: 's' }], [200, { _id: 'f' }], [200, { _id: 'up' }], [200, {}], [200, {}],
        [200, { _id: 'file' }], [200, { warnings: [] }]);
    const j = job({ 'sub-01/x.nii': 'abcde' });
    await run(j, me, 2);
    assert.equal(j.status, 'ready');
    assert.deepEqual(paths(calls), ['bids_import/staging', 'folder', 'file', 'file/chunk', 'file/chunk',
        'file/chunk', 'bids_import/staging/s/check']);
    assert.ok(calls.every((c) => !c.url.includes('sub-01')));
    assert.deepEqual([totals(j).done, totals(j).sent], [1, 5]);
});

test('errore di rete: la coda si ferma e riprende dal byte ricevuto', async () => {
    fakeStorage();
    fakeFetch([200, { _id: 's' }], [200, { _id: 'up' }], [200, {}], new Error('offline'));
    const j = job({ 'a.json': 'abcd' });
    await run(j, me, 2);
    assert.equal(j.status, 'paused');
    assert.match(j.reason, /reach Girder/);
    assert.equal(j.entries[0].uploadId, 'up');

    const calls = fakeFetch([200, []], [200, { offset: 2 }], [200, { _id: 'file' }], [200, { warnings: [] }]);
    await run(j, me, 2);
    assert.equal(j.status, 'ready');
    assert.deepEqual(paths(calls), ['item', 'file/offset', 'file/chunk', 'bids_import/staging/s/check']);
    assert.match(calls[2].url, /offset=2/);
});

test('sessione: 401 ferma, un altro utente non manda richieste', async () => {
    fakeStorage();
    fakeFetch([200, { _id: 's' }], [401, { message: 'You must be logged in.' }]);
    const j = job({ a: 'x' });
    await run(j, me);
    assert.equal(j.status, 'paused');
    assert.match(j.reason, /session expired/);
    const calls = fakeFetch([200, {}]);
    await run(j, () => 'altro');
    assert.equal(calls.length, 0);
});

test('un file rifiutato non ferma gli altri; ripresa: stesso nome e dimensione saltati', async () => {
    fakeStorage();
    fakeFetch([200, [{ name: 'a', size: 1, created: '2026-01-01T00:00:00Z' }]], [400, { message: 'Bad name.' }]);
    const j = job({ a: 'x', b: 'y' }, { staging: { _id: 's' } });
    await run(j, me);
    assert.equal(j.status, 'incomplete');
    assert.deepEqual(j.entries.map((e) => [e.status, e.error]), [['skipped', ''], ['failed', 'Bad name.']]);
    retryFailed(j);
    assert.equal(j.entries[1].status, 'pending');
});

test('staging da riprendere: stesso nome e destinazione', async () => {
    fakeStorage();
    fakeFetch([200, [{ _id: 'root' }]], [200, [
        { _id: 'old', bidsImport: { name: 'ds', destinationId: 'c', created: '2026-01-01' } },
        { _id: 'done', bidsImport: { name: 'ds', destinationId: 'c', created: '2026-03-01', promoted: true } },
        { _id: 'new', bidsImport: { name: 'ds', destinationId: 'c', created: '2026-02-01' } }]]);
    assert.equal((await findStaging('u', 'ds', 'c'))._id, 'new');
});

test('ripresa: un file cambiato sostituisce quello vecchio nello staging', async () => {
    fakeStorage();
    const staging = { _id: 's', bidsImport: { destinationId: 'c' } };
    const calls = fakeFetch([200, { _id: 'f' }], [200, [{ _id: 'old', name: 'x.json', size: 99 }]], [200, {}],
        [200, { _id: 'up' }], [200, { _id: 'file' }], [200, { warnings: [] }]);
    const j = job({ 'sub-01/x.json': 'abc' }, { staging });
    await run(j, me, 10);
    assert.equal(j.status, 'ready');
    assert.deepEqual(paths(calls), ['folder', 'item', 'item/old', 'file', 'file/chunk',
        'bids_import/staging/s/check']);
    assert.equal(calls[2].method, 'DELETE');
});

test('ripresa: un sidecar con stessa dimensione e data vecchia si ricarica comunque', async () => {
    fakeStorage();
    const old = { _id: 'old', name: 'x.json', size: 3, created: '2026-01-01T00:00:00Z' };
    const calls = fakeFetch([200, [old]], [200, {}], [200, { _id: 'up' }], [200, { _id: 'file' }],
        [200, { warnings: [] }]);
    const j = job({ 'x.json': 'abc' }, { staging: { _id: 's' } });
    await run(j, me, 10);
    assert.equal(j.entries[0].status, 'done');
    assert.deepEqual(paths(calls).slice(0, 2), ['item', 'item/old']);
});
