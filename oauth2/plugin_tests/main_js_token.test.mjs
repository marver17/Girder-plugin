// Esecuzione: node --test oauth2/plugin_tests/main_js_token.test.mjs (nessuna dipendenza).
// Controllo sul sorgente: main.js non deve lasciare girderToken nella cronologia.
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const src = readFileSync(new URL('../girder_oauth/web_client/main.js', import.meta.url), 'utf8');

test('il token viene rimosso dall URL con history.replaceState', () => {
    assert.match(src, /history\.replaceState\(/);
});

test('non si assegna window.location.search (lascerebbe il token nella cronologia)', () => {
    assert.doesNotMatch(src, /window\.location\.search\s*=/);
});
