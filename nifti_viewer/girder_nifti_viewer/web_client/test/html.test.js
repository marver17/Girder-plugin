// Test (node --test) contro il modulo PURO atteso `utils/html.js` (nessun import girder).
// Firme richieste: esc(value) e errorAlertHtml(title, message) -> string,
// usata da NiftiView.js ~277 (errore di caricamento) e ~622 (errore widget).
import test from 'node:test';
import assert from 'node:assert/strict';
import { esc, errorAlertHtml } from '../utils/html.js';

const XSS = '<img src=x onerror=alert(1)>';

test('esc neutralizza i caratteri HTML', () => {
    assert.equal(esc(XSS), '&lt;img src=x onerror=alert(1)&gt;');
});

test('alert di errore: titolo e messaggio come testo', () => {
    const html = errorAlertHtml(XSS, XSS);
    assert.ok(!html.includes('<img'), html);
    assert.ok(html.includes('&lt;img'), html);
});
