import assert from 'node:assert/strict';
import { test } from 'node:test';

import { fakeFetch, fakeStorage } from './fake.js';

import { places, pool, validationText } from '../src/api/datasets.js';
import {
    badge, failureText, filterUnits, toolName, matchLabels, natural, parseLabels, readFilters, sortUnits, suffixText, toTsv, toggle,
} from '../src/matrix.js';

const unit = (subject, session, status = {}, datatypes = { anat: { T1w: 1 } }) =>
    ({ id: `${subject}_${session}`, subject, session, status, datatypes });
const UNITS = [
    unit('sub-10', null, { mriqc: { status: 'completed' } }),
    unit('sub-2', 'ses-1', { mriqc: { status: 'error' } }, { anat: { T1w: 1 }, func: { bold: 3 } }),
    unit('sub-1', 'ses-2', { mriqc: { status: 'queued', message: 'Waiting for a worker' } }),
    unit('sub-1', 'ses-1', { mriqc: { status: 'processing' } }),
];
const ids = (units) => units.map((u) => u.id);

test('ordine naturale, per stato e al contrario', () => {
    assert.ok(natural('sub-2', 'sub-10') < 0);
    assert.deepEqual(ids(sortUnits(UNITS, 'subject')), ['sub-1_ses-1', 'sub-1_ses-2', 'sub-2_ses-1', 'sub-10_null']);
    assert.deepEqual(ids(sortUnits(UNITS, 'mriqc')), ['sub-2_ses-1', 'sub-1_ses-2', 'sub-1_ses-1', 'sub-10_null']);
    assert.equal(sortUnits(UNITS, '-subject')[0].subject, 'sub-10');
});

test('etichette incollate: separatori, lista esatta, mancanti, una sola parziale', () => {
    assert.deepEqual(parseLabels(' sub-01, sub-02\nsub-03;\tsub-04 '), ['sub-01', 'sub-02', 'sub-03', 'sub-04']);
    const list = matchLabels(UNITS, 'sub-1\nsub-99');
    assert.deepEqual(ids(list.units), ['sub-1_ses-2', 'sub-1_ses-1']);
    assert.deepEqual(list.missing, ['sub-99']);
    assert.equal(matchLabels(UNITS, 'sub-1').units.length, 2); // esiste: non prende sub-10
    assert.equal(matchLabels(UNITS, 'sub-').units.length, 4);
    assert.deepEqual(ids(matchLabels(UNITS, 'sub-1_ses-2 sub-2/ses-1').units), ['sub-2_ses-1', 'sub-1_ses-2']);
});

test('filtri dalla query', () => {
    const run = (query) => ids(filterUnits(UNITS, readFilters(query)).units);
    assert.deepEqual(run({ mod: 'func' }), ['sub-2_ses-1']);
    assert.equal(run({ mod: '-func' }).length, 3);
    assert.deepEqual(run({ 's.mriqc': 'queued' }), ['sub-1_ses-2']);
    assert.deepEqual(run({ 's.mriqc': 'running' }), ['sub-1_ses-1']);
    assert.equal(run({ 's.mriqc': 'nonsense' }).length, 4);
    assert.deepEqual(run({ 's.other': 'none' }).length, 4);
    assert.deepEqual(run({ attention: '1' }), ['sub-2_ses-1', 'sub-1_ses-2']);
});

test('badge: in coda, in attesa col motivo, fallito, mai lanciato', () => {
    assert.equal(badge({ status: 'queued' }).kind, 'queued');
    assert.deepEqual(badge({ status: 'queued', message: 'Waiting for a worker' }),
        { kind: 'waiting', text: 'Waiting', reason: 'Waiting for a worker' });
    assert.equal(badge({ status: 'error' }).text, 'Failed');
    assert.equal(badge(undefined).kind, 'none');
});

test('selezione con Shift sull’elenco mostrato', () => {
    const list = ['a', 'b', 'c', 'd'];
    let sel = toggle(new Set(['z']), list, 'a', null, false);
    sel = toggle(sel, list, 'c', 'a', true);
    assert.deepEqual([...sel].sort(), ['a', 'b', 'c', 'z']);
    sel = toggle(sel, list, 'b', 'c', true);
    assert.deepEqual([...sel].sort(), ['a', 'z']);
    assert.deepEqual([...toggle(new Set(), list, 'b', 'nascosta', true)], ['b']);
});

test('TSV e suffissi', () => {
    assert.equal(suffixText({ T1w: 1, FLAIR: 1 }), 'FLAIR, T1w');
    assert.equal(suffixText({ bold: 3 }), 'bold×3');
    const tsv = toTsv([UNITS[0], unit('=sub\t1', 'ses-1')], [{ id: 'mriqc' }]);
    assert.equal(tsv, 'subject\tsession\tdatatypes\tmriqc\nsub-10\tn/a\tanat\tcompleted\n'
        + "'=sub 1\tses-1\tanat\tnot_run\n");
});

test('validazione e pool', async () => {
    assert.equal(validationText({}), 'not run');
    assert.equal(validationText({ status: 'completed', results: { errors: 1 } }), '1 error, 0 warnings');
    assert.equal(validationText({ status: 'completed', errors: 0, warnings: 2 }), '0 errors, 2 warnings');
    assert.equal(validationText(null), 'not run');
    let active = 0;
    let most = 0;
    await pool([1, 2, 3, 4, 5], async () => {
        most = Math.max(most, ++active);
        await null;
        active--;
    }, 2);
    assert.equal(most, 2);
});

test('dove sta ogni dataset: collezione e cartella, o dataset madre per i derivati', async () => {
    fakeStorage();
    const derivative = { description: { DatasetType: 'derivative' } };
    const inC = { baseParentType: 'collection', baseParentId: 'c' };
    const calls = fakeFetch([200, { name: 'derivatives', parentId: 'raw' }], [200, [{ _id: 'c', name: 'Study' }]]);
    const found = await places([
        { _id: 'raw', name: 'ds', bids: { description: { Name: 'Raw one' } }, parentCollection: 'collection', ...inC },
        { _id: 'm', bids: derivative, parentCollection: 'folder', parentId: 'd', ...inC },
        { _id: 'n', bids: derivative, parentCollection: 'folder', parentId: 'd', ...inC },
        { _id: 'alone', bids: derivative, parentCollection: 'collection', ...inC }]);
    assert.deepEqual([...found.nested], ['m', 'n']);
    assert.equal(found.where.get('raw'), 'Study');
    assert.equal(found.where.get('m'), 'Study / derivative of Raw one');
    assert.equal(calls.length, 2); // la cartella madre comune e le collezioni, una volta sola

    fakeFetch([403, { message: 'no' }]);
    const hidden = await places([{ _id: 'm', bids: derivative, parentCollection: 'folder', parentId: 'd' }]);
    assert.deepEqual([hidden.nested.size, hidden.where.get('m')], [0, '']);
});

test('etichette del soggetto con e senza sub-', () => {
    const found = matchLabels(UNITS, '2 sub-10');
    assert.deepEqual([ids(found.units), found.missing], [['sub-10_null', 'sub-2_ses-1'], []]);
    assert.deepEqual(ids(matchLabels(UNITS, '1/ses-2').units), ['sub-1_ses-2']);
    assert.deepEqual(matchLabels(UNITS, '1 99').missing, ['99']);
});

test('nomi delle pipeline e testo di un run fallito', () => {
    const mriqc = { id: 'mriqc', title: 'DIADEMA MRI QC' };
    assert.equal(toolName(mriqc), 'MRIQC');
    assert.equal(toolName({ id: 'altro', title: 'DIADEMA Altro' }), 'Altro');
    assert.equal(failureText(mriqc, 'Error while running the job.', 'bad header'), 'MRIQC failed: bad header');
    assert.equal(failureText({ id: 'freesurfer', title: '' }, null, ''), 'FreeSurfer failed (see log)');
    assert.equal(failureText(mriqc, 'Out of memory: limit 8 GiB', ''), 'Out of memory: limit 8 GiB');
    assert.equal(badge({ status: 'processing' }).text, 'Running');
});
