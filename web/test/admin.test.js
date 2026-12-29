import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
    OAUTH_KEYS, apiKeyRow, assetstoreRow, freshSecrets, newWorker, oauthPayload, readableKeys, workerRows,
    workersPayload, toApprove } from '../src/admin.js';

test('segreti: non arrivano nello stato e non si chiedono', () => {
    assert.equal('key' in apiKeyRow({ _id: '1', key: 'synthetic-key' }), false);
    assert.equal(JSON.stringify(assetstoreRow({ type: 2, bucket: 'b', secret: 'synthetic' })).includes('synthetic'),
        false);
    assert.equal(OAUTH_KEYS.some((k) => k.endsWith('_secret')), false);
    assert.equal(readableKeys.includes('core.smtp.password'), false);
});

test('worker: nessun secret parte, nuovi e rigenerati lo chiedono; i generati restano a video', () => {
    const rows = workerRows([{ name: 'a', mode: 'pull', tools: ['mriqc'], enabled: true, hasSecret: true },
        { name: 'b', url: 'http://b:8000', tools: ['lstai'], hasSecret: true, secret: 'N0' }]);
    assert.equal(JSON.stringify(rows).includes('N0'), false);
    rows[1].regenerate = true;
    const added = { ...newWorker(), name: 'c', url: 'http://c:1', tools: 'mriqc, x' };
    const sent = workersPayload([...rows, added]);
    assert.equal(sent.some((w) => 'secret' in w || 'hasSecret' in w), false);
    assert.deepEqual(sent.map((w) => !!w.regenerate), [false, true, true]);
    assert.deepEqual(sent[2].tools, ['mriqc', 'x']);
    const first = freshSecrets([], [{ name: 'a' }, { name: 'b', secret: 'N2' }, { name: 'c', secret: 'N3' }]);
    assert.deepEqual(first.map((w) => w.secret), ['N2', 'N3']);
    // secondo salvataggio: b rimosso, c invariato (il server non lo rimanda), a rigenerato
    assert.deepEqual(freshSecrets(first, [{ name: 'a', secret: 'N4' }, { name: 'c' }]).map((w) => w.secret),
        ['N4', 'N3']);
});

test('oauth: il client secret parte solo se scritto; senza client ID si cancella', () => {
    const values = { 'oauth.keycloak_client_id': 'ng', 'oauth.keycloak_server_url': 'https://sso.example.org',
        'oauth.keycloak_realm': 'r', 'oauth.github_client_id': '' };
    const kept = oauthPayload('keycloak', values, '');
    assert.equal(kept.some((s) => s.key.endsWith('_secret')), false);
    assert.deepEqual(kept.at(-1).value, ['keycloak']);
    assert.equal(oauthPayload('keycloak', values, '123').find((s) => s.key.endsWith('_secret')).value, '"123"');
    const stored = { ...values, 'oauth.github_client_id': 'old' };
    const removed = oauthPayload('github', values, '', stored);
    assert.equal(removed.find((s) => s.key === 'oauth.github_client_secret').value, '""');
    // gli altri provider contano per la copia salvata, non per il modulo
    const draft = { ...values, 'oauth.google_client_id': 'not-saved' };
    assert.deepEqual(oauthPayload('keycloak', draft, '', values).at(-1).value, ['keycloak']);
});

test('manifest da approvare: nuovi, cambiati e da aggiornare; mai quelli rifiutati', () => {
    const names = toApprove({ a: { current: false }, b: { current: true }, c: { current: true, refresh: true },
        d: { current: false, error: 'no' } }).map(([t]) => t);
    assert.deepEqual(names, ['a', 'c']);
});
