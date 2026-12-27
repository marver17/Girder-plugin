import assert from 'node:assert/strict';
import { test } from 'node:test';

import events from '../src/api/events.js';
import {
    getCurrentUser, loadUser, loginWithPassword, logout, needsOtp, startSession, takeTokenFromUrl,
} from '../src/auth.js';
import { fakeFetch, fakeStorage } from './fake.js';

const storage = fakeStorage();

const win = (href, started = true) => {
    const replaced = [];
    const flags = new Map(started ? [['ng.oauth', '1']] : []);
    return {
        replaced,
        location: { href },
        localStorage: storage,
        sessionStorage: { getItem: (k) => flags.get(k) ?? null, removeItem: (k) => flags.delete(k) },
        history: { replaceState: (s, t, url) => replaced.push(url) },
    };
};

test('token dall\'URL: salvato, tolto dalla query, hash e altri parametri conservati', () => {
    const w = win('http://h/app/?a=1&girderToken=abc#folder/9');
    takeTokenFromUrl(w);
    assert.equal(storage.getItem('girderToken'), 'abc');
    assert.deepEqual(w.replaced, ['/app/?a=1#folder/9']);
    const plain = win('http://h/app/#item/1');
    takeTokenFromUrl(plain);
    assert.deepEqual(plain.replaced, []);
    const empty = win('http://h/app/?girderToken=');
    takeTokenFromUrl(empty);
    assert.deepEqual(empty.replaced, ['/app/']);
    assert.equal(storage.getItem('girderToken'), 'abc');
    const forged = win('http://h/app/?girderToken=other', false); // link altrui: tolto e ignorato
    takeTokenFromUrl(forged);
    assert.deepEqual(forged.replaced, ['/app/']);
    assert.equal(storage.getItem('girderToken'), 'abc');
});

test('OAuth abbandonato: una visita senza token toglie il segno, il link di dopo e\' ignorato', () => {
    storage.removeItem('girderToken');
    const w = win('http://h/app/#item/1'); // segno rimasto da un accesso mai concluso
    takeTokenFromUrl(w);
    w.location.href = 'http://h/app/?girderToken=other';
    assert.equal(takeTokenFromUrl(w), false);
    assert.equal(storage.getItem('girderToken'), null);
});

test('sessione: utente, scadenza senza 401, con 401, errore di rete', async () => {
    const logins = [];
    const expired = [];
    events.on('g:login', (u) => logins.push(u?.login ?? null));
    events.on('g:sessionExpired', (e) => expired.push(e.returnTo));
    globalThis.location = { hash: '#folder/9' };
    let onVisible;
    const doc = { visibilityState: 'visible', addEventListener: (n, fn) => { onVisible = fn; } };
    const me = [200, { _id: 'u', login: 'ada' }];

    storage.setItem('girderToken', 't1');
    fakeFetch(me);
    await startSession(doc);
    assert.equal(getCurrentUser().login, 'ada');

    fakeFetch([500, { message: 'boom' }]);
    await assert.rejects(loadUser());
    assert.equal(getCurrentUser().login, 'ada');
    assert.equal(storage.getItem('girderToken'), 't1');

    fakeFetch([200, null]); // token scaduto: 200 e null
    onVisible();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(getCurrentUser(), null);
    assert.equal(storage.getItem('girderToken'), null);
    assert.deepEqual(expired, ['#folder/9']);

    storage.setItem('girderToken', 't2');
    fakeFetch(me);
    await loadUser();
    fakeFetch([401, { message: 'You must be logged in.' }]);
    await assert.rejects(loadUser());
    assert.equal(getCurrentUser(), null);
    assert.equal(expired.length, 2);
    assert.deepEqual(logins, ['ada', null, 'ada', null]);

    fakeFetch([200, null]); // anonimo senza token: nessun avviso di scadenza
    assert.equal(await loadUser(), null);
    assert.equal(expired.length, 2);
});

test('login con password: Basic UTF-8, OTP, nessun token vecchio; logout ripulisce', async () => {
    storage.setItem('girderToken', 'stale');
    const calls = fakeFetch([401, { message: 'User authentication must include a one-time password (header).' }]);
    const error = await loginWithPassword('ada', 'pàss:€').catch((e) => e);
    assert.ok(needsOtp(error));
    assert.ok(!needsOtp({ responseJSON: { message: 'Login failed.' } }));
    assert.equal(calls[0].headers['Girder-Token'], undefined);
    assert.equal(calls[0].headers['Girder-OTP'], undefined);
    const basic = calls[0].headers['Girder-Authorization'].slice('Basic '.length);
    assert.equal(Buffer.from(basic, 'base64').toString('utf8'), 'ada:pàss:€');

    const ok = fakeFetch([200, { user: { _id: 'u', login: 'ada' }, authToken: { token: 'fresh' } }]);
    await loginWithPassword('ada', 'x', '123456');
    assert.equal(ok[0].headers['Girder-OTP'], '123456');
    assert.equal(storage.getItem('girderToken'), 'fresh');
    assert.equal(getCurrentUser().login, 'ada');

    storage.setItem('diadema.batch.r1', 'b');
    storage.setItem('diadema.batch.r2', 'b');
    storage.setItem('keep', '1');
    fakeFetch(new Error('offline'));
    await assert.rejects(logout());
    assert.equal(storage.getItem('girderToken'), 'fresh'); // il token vale ancora sul server
    const out = fakeFetch([200, { message: 'Logged out.' }]);
    await logout();
    assert.equal(out[0].method, 'DELETE');
    assert.equal(out[0].headers['Girder-Token'], 'fresh');
    assert.deepEqual(['girderToken', 'diadema.batch.r1', 'diadema.batch.r2', 'keep'].map((k) => storage.getItem(k)),
        [null, null, null, '1']);
    assert.equal(getCurrentUser(), null);
});
