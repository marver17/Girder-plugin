import test from 'node:test';
import assert from 'node:assert/strict';
import { alreadyThere, collectEntries, datasetName, findResumable, formatSize, preview, previewHtml, resumeHtml, uploadAllowed, warningsHtml, DATASET_NAME } from '../views/upload.js';

const f = (p, size = 10) => ({ webkitRelativePath: p, size });
const FILES = [
    f('ds001/dataset_description.json'), f('ds001/participants.tsv'), f('ds001/.bidsignore'),
    f('ds001/.DS_Store'), f('ds001/.git/config'), f('ds001/sub-01/._x.nii.gz'),
    f('ds001/sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz', 1000),
    f('ds001/sub-01/ses-01/anat/sub-01_ses-01_T1w.json'),
    f('ds001/sub-01/ses-02/func/sub-01_ses-02_task-rest_bold.nii.gz'),
    f('ds001/sub-02/anat/sub-02_T1w.nii.gz'),
    f('ds001/derivatives/mriqc/dataset_description.json'),
];

test('percorsi relativi, file di sistema e cartelle nascoste esclusi', () => {
    const { top, entries, skipped } = collectEntries(FILES);
    assert.equal(top, 'ds001');
    assert.equal(skipped, 3);
    assert.ok(entries.some((e) => e.path === '.bidsignore'));
    assert.ok(entries.every((e) => !e.path.startsWith('ds001/')));
});

test('anteprima: soggetti, sessioni, tipi di dato', () => {
    const p = preview(collectEntries(FILES).entries);
    assert.equal(p.hasDescription, true);
    assert.deepEqual(p.subjects.map((s) => [s.name, s.sessions, s.datatypes, s.files]), [
        ['sub-01', ['ses-01', 'ses-02'], ['anat', 'func'], 3],
        ['sub-02', [], ['anat'], 1],
    ]);
    assert.equal(p.sessions, 2);
    assert.deepEqual(p.datatypes, ['anat', 'func']);
    assert.deepEqual(p.other, ['derivatives']);
});

test('nome del dataset valido per il server', () => {
    assert.equal(datasetName('My Study (2026)'), 'My_Study_2026');
    assert.equal(datasetName('__x'), 'x');
    assert.equal(datasetName(''), 'bids-dataset');
    assert.ok(['My Study (2026)', '...', 'a'.repeat(300)].every((n) => DATASET_NAME.test(datasetName(n))));
});

test('html con escape e avvisi raggruppati', () => {
    const XSS = '<img src=x onerror=alert(1)>';
    const p = preview(collectEntries([f(`d/sub-${'a'}/${XSS}/x`), f(`d/${XSS}/y`)]).entries);
    assert.ok(!previewHtml(p, 2).includes('<img'));
    assert.match(previewHtml(p), /No <code>dataset_description\.json<\/code>/);
    const html = warningsHtml({ warnings: [
        { code: 'INVALID_FILENAME', path: XSS }, { code: 'INVALID_FILENAME', path: 'b' }, { code: XSS, path: 'c' },
    ] });
    assert.ok(!html.includes('<img'));
    assert.match(html, /3 structure warnings/);
    assert.match(html, /File name does not follow BIDS<\/strong> <span class="badge">2/);
    assert.match(warningsHtml({ warnings: [] }), /No structure problems/);
    assert.equal(formatSize(1536), '1.5 KB');
});

test('upload consentito fuori dai dataset e in derivatives/', () => {
    const c = (...xs) => xs.map(([name, bids]) => ({ name, bids }));
    assert.equal(uploadAllowed(c(['study'])), true);
    assert.equal(uploadAllowed(c(['study'], ['ds', {}])), false);  // radice di un dataset
    assert.equal(uploadAllowed(c(['study'], ['ds', {}], ['sub-01'], ['anat'])), false);  // dentro
    assert.equal(uploadAllowed(c(['ds', {}], ['derivatives'])), true);
    assert.equal(uploadAllowed(c(['ds', {}], ['derivatives'], ['mriqc', {}], ['sub-01'])), false);
});

test('ripresa: staging non pubblicato dello stesso dataset e destinazione, il piu\' recente', () => {
    const st = (id, name, dest, created, promoted) => ({ _id: id, size: 2048,
        bidsImport: { name, destinationId: dest, created, ...(promoted ? { promoted: created } : {}) } });
    const folders = [
        st('a', 'ds', 'D1', '2026-12-20T10:00:00Z'), st('b', 'ds', 'D1', '2026-12-22T10:00:00Z'),
        st('c', 'ds', 'D1', '2026-12-23T10:00:00Z', true), st('d', 'ds', 'D2', '2026-12-23T11:00:00Z'),
        st('e', 'other', 'D1', '2026-12-23T12:00:00Z'), { _id: 'f', name: 'not a staging' },
    ];
    assert.equal(findResumable(folders, 'ds', 'D1')._id, 'b');
    assert.equal(findResumable(folders, 'ds', 'D3'), null);
    assert.equal(findResumable(null, 'ds', 'D1'), null);
    const html = resumeHtml(st('x', '<img src=x>', 'D1', '2026-12-22T10:00:00Z'));
    assert.match(html, /Continue the unpublished upload of this dataset started on/);
    assert.match(html, /g-bids-up-resume-check" checked/);
    assert.equal(resumeHtml(null), '');
});

test('file gia\' nello staging: stessa dimensione e non modificato dopo l\'upload', () => {
    const item = { size: 10, created: '2026-12-22T10:00:00.000000+00:00' };
    const at = Date.parse('2026-12-22T10:00:00Z');
    assert.equal(alreadyThere(item, { size: 10, lastModified: at - 1000 }), true);
    assert.equal(alreadyThere(item, { size: 11, lastModified: at - 1000 }), false);
    assert.equal(alreadyThere(item, { size: 10, lastModified: at + 1000 }), false);  // corretto dopo
    assert.equal(alreadyThere(undefined, { size: 10, lastModified: 0 }), false);
    assert.equal(alreadyThere({ size: 10, created: 'n/a' }, { size: 10, lastModified: 0 }), false);
});
