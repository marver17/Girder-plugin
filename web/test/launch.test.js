import assert from 'node:assert/strict';
import { test } from 'node:test';

import { defaults, launchTools, nothingPicked, requestParams, resultsHtml, roleDefault } from '../src/launch.js';

test('lancio: senza manifest solo MRIQC; i tool a manifest si aggiungono', () => {
    const none = launchTools({});
    assert.deepEqual(none.map((t) => [t.id, !!t.unavailable]),
        [['mriqc', false], ['freesurfer', true], ['lstai', true]]);
    const extra = { synth: { tool: 'synth', name: 'Synth', level: 'session', params: {} } };
    assert.equal(launchTools(extra).at(-1).id, 'synth');
});

test('parametri della richiesta: file scelti solo col modulo aperto', () => {
    const mriqc = launchTools()[0];
    assert.equal(defaults(mriqc).timeout, 1800);
    assert.ok(nothingPicked(mriqc, true, { selected: [] }));
    assert.ok(!nothingPicked(mriqc, false, { selected: [] }) && !nothingPicked(mriqc, true, { selected: ['a'] }));
    assert.deepEqual(requestParams(mriqc, { timeout: 1800 }, null), { timeout: 1800 });
    assert.deepEqual(requestParams(mriqc, {}, { selected: ['a', 'b'] }), { selectedFileIds: 'a,b' });
    assert.deepEqual(requestParams(mriqc, {}, { t1wFileId: 't', t2wFileId: '' }), { t1wFileId: 't' });
    assert.equal(roleDefault([{ file_id: 'c', name: 'x_ce-gad_T1w', modality: 'T1w' },
        { file_id: 'p', name: 'x_T1w', modality: 'T1w' }], 'T1w'), 'p');
});

test('risultati: campi scelti dall\'admin, tool spento, valori con escape', () => {
    const tool = { id: 'mriqc', label: 'MRIQC' };
    const results = { metrics: { snr: 3, '<img>': '<script>' } };
    const html = resultsHtml(tool, results);
    assert.ok(html.includes('&lt;script&gt;') && !html.includes('<script>'));
    assert.ok(!resultsHtml(tool, results, { 'diadema.widget_fields_mriqc': ['snr'] }).includes('script'));
    assert.equal(resultsHtml(tool, results, { 'diadema.widget_enabled': { mriqc: false } }), '');
});
