import assert from 'node:assert/strict';
import { test } from 'node:test';

import { assetstoreForm, assetstorePayload } from '../src/admin.js';
import { cancelText, progressText } from '../src/batch.js';
import { isSystem, placeOf, titleLabel, titleWithoutLabel } from '../src/jobs.js';
import { countContent, remove } from '../src/api/manage.js';
import { launchTools, paramList, planText, refusal } from '../src/launch.js';
import { fakeFetch, fakeStorage } from './fake.js';

const MRIQC = { tool: 'mriqc', name: 'MRIQC', level: 'session', inputs: { mode: 'all_matching',
    modalities: ['T1w', 'T2w', 'bold', 'dwi'] },
params: { timeout: { type: 'integer', label: 'Timeout (seconds)', default: 1800 },
    ants_float: { type: 'boolean', label: 'ANTs float precision', flag: '--ants-float', default: false } } };

test('MRIQC: le immagini che il tool non accetta, col motivo; senza manifest valgono le modalita\' fisse', () => {
    for (const tool of [launchTools({ mriqc: MRIQC })[0], launchTools({})[0]]) {
        assert.equal(refusal(tool, { modality: 'T1w' }), '');
        assert.match(refusal(tool, { modality: 'FLAIR' }), /^FLAIR is not accepted\. .*accepts T1w, T2w, bold, dwi\.$/);
        assert.match(refusal(tool, { modality: null }), /^Modality not recognised/);
    }
});

test('riepilogo: etichetta e flag al posto delle chiavi interne; destinazione dei soli default', () => {
    const tool = launchTools({ mriqc: MRIQC })[0];
    assert.deepEqual(paramList(tool, { ants_float: true, timeout: 1800, modality: '' }),
        [['ANTs float precision (--ants-float)', 'yes'], ['Timeout (seconds)', 1800]]);
    const plan = { folder: 'derivatives/mriqc', variant: null, effective: { ants_float: true, timeout: 60 } };
    const text = planText(tool, plan, [plan]);
    assert.match(text, /Destination: derivatives\/mriqc\n/);
    assert.match(text, /ANTs float precision \(--ants-float\): yes/);
    assert.doesNotMatch(text, /ants_float|timeout:/);
    assert.match(planText(tool, { ...plan, effective: {} }, [plan]), /Parameters: tool defaults\n/);
});

test('annullo di un batch: messaggio e avanzamento solo mentre si lavora', () => {
    assert.equal(cancelText({ cancelled: 2, skipped: 1,
        details: { skipped: [{ reason: 'not part of this batch' }] } }),
    '2 jobs cancelled; 1 skipped: not part of this batch');
    assert.equal(cancelText({ cancelled: 1, skipped: 0 }), '1 job cancelled');
    const progress = { message: 'running', current: 1, total: 5 };
    assert.equal(progressText({ status: 'running', progress }), 'running · 20%');
    assert.equal(progressText({ status: 'cancelled', progress }), '');
    assert.equal(progressText({ status: 'cancelling', progress }), '');
});

test('job: di sistema, etichette dal titolo, dataset e unita\' dalle cartelle', () => {
    assert.deepEqual(['celery', 'local', 'diadema_mriqc', 'bids_hive.x'].map((type) => isSystem({ type })),
        [true, true, false, false]);
    const job = { title: 'DIADEMA MRI QC – sub-01 / ses-1' };
    assert.equal(titleLabel(job), 'sub-01 / ses-1');
    assert.equal(titleWithoutLabel(job), 'DIADEMA MRI QC');
    const chain = [{ _id: 'c', name: 'study' }, { _id: 'd', name: 'ds' }, { name: 'sub-01' }, { name: 'ses-1' }];
    assert.deepEqual(placeOf(chain), { dataset: chain[1], unit: 'sub-01 / ses-1' });
    assert.equal(placeOf([{ name: 'study' }]), null);
});

test('cancellazione: conteggio del sottoalbero e attesa del job di Girder', async () => {
    fakeStorage();
    fakeFetch([200, { nItems: 2 }], [200, [{ _id: 'b' }]], [200, { nItems: 3 }], [200, []]);
    assert.deepEqual(await countContent('folder', 'a'), { folders: 1, items: 5, atLeast: false });
    const calls = fakeFetch([200, {}], [200, { _id: 'a' }], [400, { message: 'Invalid folder id' }]);
    assert.equal(await remove('folder', 'a', { wait: 1 }), true);
    assert.deepEqual(calls.map((c) => c.method), ['DELETE', 'GET', 'GET']);
    fakeFetch([200, {}], [200, { _id: 'a' }]);
    assert.equal(await remove('folder', 'a', { tries: 2, wait: 1 }), false);
});

test('cancellazione: oltre 200 cartelle il conteggio e\' un minimo', async () => {
    fakeStorage();
    const many = Array.from({ length: 200 }, (_, i) => ({ _id: `f${i}` }));
    fakeFetch([200, many], ...Array.from({ length: 199 }, () => [[200, { nItems: 1 }], [200, []]]).flat());
    assert.deepEqual(await countContent('collection', 'c'), { folders: 200, items: 199, atLeast: true });
});

test('assetstore: il secret non entra nel modulo e senza uno nuovo si rimanda quello di prima', () => {
    const form = assetstoreForm({ type: 2, name: 's3', bucket: 'b', secret: 'synthetic' });
    assert.equal(form.secret, '');
    assert.equal(assetstorePayload(form, true, 'stored').secret, 'stored');
    assert.equal(assetstorePayload({ ...form, secret: 'new' }, true, 'stored').secret, 'new');
    const fs = { ...assetstoreForm(), name: 'fs', root: '/data', perms: '600' };
    assert.deepEqual(assetstorePayload(fs), { name: 'fs', type: 0, root: '/data', perms: '600' });
    assert.equal(assetstorePayload(fs, true).perms, '600');
    assert.equal(assetstoreForm({ type: 0, perms: 384 }).perms, '600');
});
