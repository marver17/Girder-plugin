import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import events from '../src/api/events.js';
import { restRequest } from '../src/api/rest.js';
import { fakeFetch, fakeStorage } from './fake.js';

let storage;
beforeEach(() => {
    storage = fakeStorage();
});

test('GET: dati in query, token solo nell\'header', async () => {
    storage.setItem('girderToken', 'tok');
    const calls = fakeFetch([200, [{ _id: '1' }]]);
    assert.deepEqual(await restRequest({ url: 'item', data: { folderId: 'f', name: 'a b&c' } }), [{ _id: '1' }]);
    assert.equal(calls[0].url, '/api/v1/item?folderId=f&name=a+b%26c');
    assert.equal(calls[0].headers['Girder-Token'], 'tok');
    assert.ok(!calls[0].url.includes('tok'));
});

test('POST e DELETE: corpo form-encoded; contentType rispettato; oggetti rifiutati', async () => {
    const calls = fakeFetch([200, {}]);
    await restRequest({ url: 'x', method: 'POST', data: { dryRun: false, limit: 0, hint: null } });
    assert.equal(calls[0].body, 'dryRun=false&limit=0&hint=');
    assert.match(calls[0].headers['Content-Type'], /x-www-form-urlencoded/);
    assert.equal(calls[0].headers['Girder-Token'], undefined);
    await restRequest({ url: '/x', method: 'DELETE', data: '{"a":1}', contentType: 'application/json' });
    assert.equal(calls[1].url, '/api/v1/x');
    assert.equal(calls[1].body, '{"a":1}');
    assert.equal(calls[1].headers['Content-Type'], 'application/json');
    await assert.rejects(restRequest({ url: 'x', data: { ids: ['a'] }, error: null }), TypeError);
});

test('dataType text non interpreta il JSON', async () => {
    fakeFetch([200, { a: 1 }]);
    assert.equal(await restRequest({ url: 'file/1/download', dataType: 'text' }), '{"a":1}');
});

test('errore: status e responseJSON a .fail, .done non parte, il messaggio del server nell\'avviso', async () => {
    fakeFetch([403, { message: 'Read access denied.' }]);
    const alerts = [];
    const onAlert = (a) => alerts.push(a);
    events.on('g:alert', onAlert);
    const failed = await new Promise((resolve) => {
        restRequest({ url: 'folder/1' }).done(() => assert.fail('done')).fail(resolve);
    });
    assert.equal(failed.status, 403);
    assert.equal(failed.responseJSON.message, 'Read access denied.');
    assert.deepEqual(alerts, [{ type: 'danger', text: 'Read access denied.' }]);
    await assert.rejects(restRequest({ url: 'folder/1', error: null }));
    assert.equal(alerts.length, 1);
    events.off('g:alert', onAlert);
});

test('rete assente: status 0', async () => {
    fakeFetch(new Error('offline'));
    await assert.rejects(restRequest({ url: 'x', error: null }), { status: 0 });
});

test('401: g:unauthorized solo se il token usato e\' ancora quello corrente', async () => {
    let count = 0;
    const on = () => count++;
    events.on('g:unauthorized', on);
    fakeFetch([401, { message: 'no' }]);
    await assert.rejects(restRequest({ url: 'x', error: null }));
    assert.equal(count, 0); // anonimo
    storage.setItem('girderToken', 'new');
    await assert.rejects(restRequest({ url: 'x', girderToken: 'old', error: null }));
    assert.equal(count, 0);
    await assert.rejects(restRequest({ url: 'x', error: null }));
    assert.equal(count, 1);
    events.off('g:unauthorized', on);
});
