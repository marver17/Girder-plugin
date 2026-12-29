import test from 'node:test';
import assert from 'node:assert/strict';

import { workerManifestsHtml } from '../views/html.js';

const M = {
    version: 1, approved: null, current: false, digest: 'ab'.repeat(32), command: ['N4', '-o', '{work_dir}/n4.nii.gz'],
    suite: { id: 'toybox', title: 'Toybox' }, params: { level: { type: 'integer', flag: '-s', min: 1, max: 8 } },
    inputs: { mode: 'roles', roles: { t1w: { flag: '-i', modalities: ['T1w'], min: 1, max: 1 } } },
    results: { files: { outputs: [{ name: '{entities}_desc-n4_{suffix}.nii.gz' }] } }, resources: { cpu: 2 },
};

test('manifest offerto e non assegnato: Assign coi dettagli, niente Approve', () => {
    const html = workerManifestsHtml({ manifests: {}, available: { 'toybox-n4': M } });
    assert.ok(html.includes('g-diadema-tool-assign') && !html.includes('g-diadema-manifest-approve'));
    for (const text of ['Toybox / toybox-n4', 'not assigned', '-s', '1..8', 't1w', '-i', 'desc-n4', 'cpu']) {
        assert.ok(html.includes(text), text);
    }
});

test('assegnato: Approve solo se cambiato e valido; testo del worker escapato', () => {
    const approve = (m) => workerManifestsHtml({ manifests: { t: m } }).includes('g-diadema-manifest-approve');
    assert.ok(approve(M));
    assert.ok(!approve({ ...M, current: true, approved: 1 }));
    const update = workerManifestsHtml({ manifests: { t: { ...M, current: true, approved: 1, refresh: true } } });
    assert.ok(update.includes('g-diadema-manifest-approve') && update.includes('>Update</button>'));
    assert.ok(!approve({ ...M, error: 'bad' }));
    const xss = '<img src=x onerror=alert(1)>';
    const html = workerManifestsHtml({ available: { t: { ...M, command: [xss], error: xss, suite: { title: xss },
        params: { [xss]: { type: 'enum', values: [xss] } } } } });
    assert.ok(!html.includes('<img'));
});

test('dettagli da approvare: after, resume e inputs.derivative', () => {
    const inputs = { mode: 'roles', roles: { t2w: { flag: '-T2', after: '-T2pial', modalities: ['T2w'] } },
        resume: { flags: ['-autorecon2'], skip_roles: ['t2w'] }, derivative: 'mriqc' };
    const html = workerManifestsHtml({ available: { t: { ...M, inputs } } });
    for (const text of ['-T2pial', '-autorecon2', 'resume', 'derivative', 'mriqc']) assert.ok(html.includes(text), text);
    assert.ok(workerManifestsHtml({ available: { t: { ...M, inputs: { mode: 'dataset', derivative: 'mriqc' } } } })
        .includes('derivative'));
});
