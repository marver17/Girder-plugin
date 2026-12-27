import assert from 'node:assert/strict';
import { test } from 'node:test';

import { restoreDefaults, saveSettings, toForm, toSettings } from '../src/api/settings.js';
import { activeBanner, fetchBranding, landingPath, makeBranding, safeHref, upstreamNote } from '../src/branding.js';
import { fakeFetch, fakeStorage } from './fake.js';

const ID = 'a'.repeat(24);

test('valori mancanti o non validi: nome di ripiego, niente logo, niente colore', () => {
    const brand = makeBranding({ 'core.banner_color': 'red;x:y' }, { 'homepage.logo': '../user' });
    assert.equal(brand.name, 'NeuroGirder');
    assert.equal(brand.logo, null);
    assert.equal(brand.bannerColor, null);
    assert.equal(makeBranding({}, { 'homepage.logo': ID }).logo, `/api/v1/file/${ID}/download`);
    assert.equal(safeHref('javascript:alert(1)'), null);
    assert.equal(safeHref('https://example.org'), 'https://example.org');
});

test('i valori predefiniti di Girder diventano i nostri, solo se identici', () => {
    const brand = makeBranding({
        'core.brand_name': 'Girder', 'core.contact_email_address': 'kitware@kitware.com',
        'core.privacy_notice': 'https://www.kitware.com/privacy',
    }, {
        'homepage.header': 'Girder', 'homepage.subheader': 'Data management platform',
        'homepage.welcome_text': 'Welcome to Girder!',
    });
    assert.deepEqual(
        [brand.name, brand.header, brand.subheader, brand.welcome, brand.contact, brand.privacy],
        ['NeuroGirder', 'NeuroGirder', 'BIDS neuroimaging platform', '', '', '']);
    assert.equal(makeBranding({ 'core.brand_name': 'Girder Lab' }).name, 'Girder Lab');
});

test('banner: attivo, con testo e non scaduto', () => {
    const banner = { text: 'Down', enabled: true, until: '2030-01-01T00:00:00Z' };
    assert.equal(activeBanner(banner, Date.parse('2029-01-01')), 'Down');
    assert.equal(activeBanner(banner, Date.parse('2031-01-01')), null);
    assert.equal(activeBanner({ ...banner, enabled: false }), null);
    assert.equal(activeBanner(undefined), null);
});

test('una route assente non blocca il resto', async () => {
    fakeStorage();
    fakeFetch([200, { 'core.brand_name': 'Lab' }], [200, {}], [404, { message: 'no' }]);
    assert.equal((await fetchBranding()).name, 'Lab');
});

test('atterraggio: la collezione indicata, altrimenti l\'elenco', async () => {
    fakeStorage();
    fakeFetch([200, { landingCollection: ID }]);
    assert.equal(await landingPath(), `/collection/${ID}`);
    fakeFetch([200, { landingCollection: null }]);
    assert.equal(await landingPath(), '/collections');
    fakeFetch([400, { message: 'No matching route' }]);
    assert.equal(await landingPath(), '/collections');
});

test('salva solo cio\' che cambia, le stringhe restano stringhe, errore per chiave', async () => {
    fakeStorage();
    const before = toSettings(toForm({ 'core.brand_name': 'Lab' }));
    const form = toForm({ 'core.brand_name': 'Lab' });
    form['core.brand_name'] = '123';
    form['core.contact_email_address'] = 'no';
    const calls = fakeFetch([200, true], [400, { message: 'Bad email.' }]);
    const { saved, errors } = await saveSettings(before, toSettings(form));
    assert.equal(calls.length, 2);
    assert.deepEqual(JSON.parse(new URLSearchParams(calls[0].body).get('list')),
        [{ key: 'core.brand_name', value: '"123"' }]);
    assert.deepEqual(saved, ['core.brand_name']);
    assert.equal(errors['core.contact_email_address'].responseJSON.message, 'Bad email.');

    const deletes = fakeFetch([200, true]);
    assert.deepEqual(await restoreDefaults(['homepage.header']), {});
    assert.equal(deletes[0].url, '/api/v1/system/setting?key=homepage.header');
    assert.equal(deletes[0].method, 'DELETE');
});

test('istanza: andata e ritorno', () => {
    const instance = { banner: { text: 'x', enabled: true, until: '2030-05-01T10:00:00.000Z' }, landingCollection: ID };
    assert.deepEqual(toSettings(toForm({ 'diadema.instance': instance }))['diadema.instance'], instance);
});

test('scadenza del server: microsecondi e fuso; intatta se non si tocca o non si legge', () => {
    const banner = { text: 'x', enabled: true, until: '2999-01-01T23:59:59.999999+00:00' };
    assert.equal(activeBanner(banner, Date.parse('2999-01-01T12:00:00Z')), 'x');
    assert.equal(activeBanner(banner, Date.parse('2999-01-02T00:00:00Z')), null);
    for (const until of [banner.until, '2999-01-01T10:00:00+00:00', 'not a date']) {
        const form = toForm({ 'diadema.instance': { banner: { ...banner, until } } });
        assert.equal(Boolean(form.bannerUntil), until !== 'not a date');
        form.bannerText = 'changed';
        assert.equal(toSettings(form)['diadema.instance'].banner.until, until);
    }
    const form = toForm({ 'diadema.instance': { banner } });
    form.bannerUntil = '';
    assert.equal(toSettings(form)['diadema.instance'].banner.until, null);
});

test('nota accanto ai valori di Girder', () => {
    assert.equal(upstreamNote('core.brand_name', 'Girder'), 'Girder default — shown as NeuroGirder.');
    assert.equal(upstreamNote('core.contact_email_address', 'kitware@kitware.com'), 'Girder default — hidden.');
    assert.equal(upstreamNote('core.brand_name', 'Lab'), '');
    assert.equal(upstreamNote('homepage.markdown', ''), '');
});
