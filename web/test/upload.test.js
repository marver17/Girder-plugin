import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createJob, findStale, findStaging, removeStale, retryFailed, run, totals } from '../src/upload.js';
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

    const calls = fakeFetch([200, {}], [200, []], [200, { offset: 2 }], [200, { _id: 'file' }], [200, { warnings: [] }], [200, []]);
    await run(j, me, 2);
    assert.equal(j.status, 'ready');
    assert.deepEqual(paths(calls), ['bids_import/staging/s/check', 'item', 'file/offset', 'file/chunk', 'bids_import/staging/s/check', 'item',
        'folder']);
    assert.match(calls[3].url, /offset=2/);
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
    fakeFetch([200, {}], [200, [{ name: 'a', size: 1, created: '2026-01-01T00:00:00Z' }]], [400, { message: 'Bad name.' }]);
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
    const calls = fakeFetch([200, {}], [200, { _id: 'f' }], [200, [{ _id: 'old', name: 'x.json', size: 99 }]], [200, {}],
        [200, { _id: 'up' }], [200, { _id: 'file' }], [200, { warnings: [] }], [200, []]);
    const j = job({ 'sub-01/x.json': 'abc' }, { staging });
    await run(j, me, 10);
    assert.equal(j.status, 'ready');
    assert.deepEqual(paths(calls), ['bids_import/staging/s/check', 'folder', 'item', 'item/old', 'file', 'file/chunk',
        'bids_import/staging/s/check', 'item', 'folder']);
    assert.equal(calls[3].method, 'DELETE');
});

test('ripresa: un sidecar con stessa dimensione e data vecchia si ricarica comunque', async () => {
    fakeStorage();
    const old = { _id: 'old', name: 'x.json', size: 3, created: '2026-01-01T00:00:00Z' };
    const calls = fakeFetch([200, {}], [200, [old]], [200, {}], [200, { _id: 'up' }], [200, { _id: 'file' }],
        [200, { warnings: [] }], [200, []]);
    const j = job({ 'x.json': 'abc' }, { staging: { _id: 's' } });
    await run(j, me, 10);
    assert.equal(j.entries[0].status, 'done');
    assert.deepEqual(paths(calls).slice(1, 3), ['item', 'item/old']);
});

// staging finto: s -> a.json, sub-01/{x.nii, old.nii}, sub-02/anat/y.nii (tolto in locale)
function fakeStaging() {
    const items = { s: ['a.json'], s1: ['x.nii', 'old.nii'], s2: [], an: ['y.nii'] };
    const folders = { s: [['s1', 'sub-01'], ['s2', 'sub-02']], s1: [], s2: [['an', 'anat']], an: [] };
    const calls = [];
    globalThis.fetch = async (url, init) => {
        const { pathname, searchParams: q } = new URL(url, 'http://x');
        const path = pathname.replace('/api/v1/', '');
        calls.push(`${init.method} ${path}`);
        let body = { warnings: [] };
        if (init.method === 'DELETE') {
            const id = path.split('/')[1];
            for (const key in items) items[key] = items[key].filter((n) => `${key}-${n}` !== id);
            for (const key in folders) folders[key] = folders[key].filter(([f]) => f !== id);
            body = {};
        } else if (path === 'item') {
            body = items[q.get('folderId')].map((name) => ({ _id: `${q.get('folderId')}-${name}`, name }));
        } else if (path === 'folder') {
            body = folders[q.get('parentId')].map(([_id, name]) => ({ _id, name }));
        }
        return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
    };
    return calls;
}

test('file rimasti nello staging: elencati, tolti solo quelli, cartelle vuote dal fondo', async () => {
    fakeStorage();
    const calls = fakeStaging();
    const j = job({ 'a.json': 'x', 'sub-01/x.nii': 'y' }, { staging: { _id: 's' } });
    j.stale = await findStale(j);
    assert.deepEqual(j.stale.files.map((f) => f.path), ['sub-01/old.nii', 'sub-02/anat/y.nii']);
    assert.deepEqual(j.stale.folders.map((f) => f.path), ['sub-02/anat', 'sub-02']);
    assert.ok(calls.every((c) => c.startsWith('GET')));
    await removeStale(j);
    assert.deepEqual(calls.filter((c) => c.startsWith('DELETE')).sort(),
        ['DELETE folder/an', 'DELETE folder/s2', 'DELETE item/an-y.nii', 'DELETE item/s1-old.nii']);
    assert.deepEqual([j.status, j.stale.files, j.stale.folders, j.reason], ['ready', [], [], '']);
});

test('staging già pubblicato altrove: nessuna scrittura, né riprendendo né togliendo file', async () => {
    fakeStorage();
    const gone = [409, { message: 'This dataset has already been promoted.' }];
    let calls = fakeFetch(gone);
    const j = job({ 'a.json': 'x' }, { staging: { _id: 's' } });
    await run(j, me);
    assert.deepEqual([j.status, calls.map((c) => c.method)], ['finished', ['GET']]);
    assert.match(j.reason, /already finished/);

    calls = fakeFetch(gone);
    const k = job({ 'a.json': 'x' }, { staging: { _id: 's' } });
    k.stale = { files: [{ id: 'i', path: 'b' }], folders: [{ id: 'f', path: 'd' }] };
    await removeStale(k);
    assert.deepEqual([k.status, calls.map((c) => c.method)], ['finished', ['GET']]);
});
