/** Tappa 1a: elenco dei dataset, pagina del dataset e matrice, con dati inventati. */
import { readFile } from 'node:fs/promises';
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/s1a-${name}.png`, animations: 'disabled' });
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
const pad = (n) => String(n).padStart(2, '0');

const TOOLS = [{ id: 'mriqc', title: 'MRIQC' }, { id: 'freesurfer', title: 'FreeSurfer' },
    { id: 'lstai', title: 'LST-AI' }];
const STATES = [
    { mriqc: { status: 'completed' }, freesurfer: { status: 'completed' } },
    { mriqc: { status: 'completed' }, freesurfer: { status: 'running' } },
    { mriqc: { status: 'completed' }, freesurfer: { status: 'queued', message: 'Waiting for a worker' } },
    { mriqc: { status: 'error', message: 'Synthetic failure' }, freesurfer: { status: 'queued' } },
    {},
];

function matrix(n, extra = {}) {
    const units = Array.from({ length: n }, (_, i) => ({
        id: `u${i}`,
        subject: `sub-${pad(Math.floor(i / 2) + 1)}`,
        session: `ses-${(i % 2) + 1}`,
        datatypes: i % 2 ? { anat: { T1w: 1 } } : { anat: { T1w: 1, FLAIR: 1 }, func: { bold: 3 } },
        sizeBytes: 1000,
        status: STATES[i % STATES.length],
    }));
    const totals = Object.fromEntries(TOOLS.map((t) => [t.id, { completed: 0, failed: 0, running: 0, queued: 0, none: 0 }]));
    const names = { completed: 'completed', error: 'failed', queued: 'queued', running: 'running' };
    for (const u of units) {
        for (const t of TOOLS) totals[t.id][names[u.status[t.id]?.status] ?? 'none'] += 1;
    }
    return {
        dataset: { id: 'd1', name: 'Synthetic BIDS', subjects: Math.ceil(n / 2), sessions: n,
            datatypes: { anat: n, func: n }, sizeBytes: 84e9 },
        tools: TOOLS, units, mixedSubjects: [], totals, ...extra,
    };
}

const DATASET = { _id: 'd1', name: 'ds-synthetic', public: false, _accessLevel: 1, updated: '2026-12-20T10:00:00+00:00',
    bids: { description: { Name: 'Synthetic BIDS', DatasetType: 'raw', DatasetDOI: 'doi:10.0000/synthetic' } } };
const DERIVATIVE = { _id: 'd2', name: 'mriqc', public: true, _accessLevel: 0, updated: '2026-12-21T10:00:00+00:00',
    bids: { description: { Name: 'Synthetic derivatives', DatasetType: 'derivative' } } };
const VALIDATION = { status: 'completed', job_id: 'j1',
    results: { errors: 0, warnings: 12, codes: [
        { code: 'SIDECAR_KEY_RECOMMENDED', severity: 'warning', count: 11, message: 'Synthetic recommendation' },
        { code: 'README_FILE_MISSING', severity: 'warning', count: 1, message: '' }], timestamp: '2026-12-22T10:00:00+00:00' } };
const NESTED = { _id: 'd3', name: 'bids-validator', public: false, _accessLevel: 0, parentCollection: 'folder',
    parentId: 'dv', updated: '2026-12-22T10:00:00+00:00',
    bids: { description: { Name: 'BIDS validation', DatasetType: 'derivative',
        GeneratedBy: [{ Name: 'bids-validator', Version: '2.0' }] } },
    summary: { subjects: null, sessions: null, datatypes: null, sizeBytes: null, validation: null } };
DATASET.summary = { subjects: 6, sessions: 12, datatypes: { anat: 12, func: 12 }, sizeBytes: 84e9,
    validation: { status: 'completed', errors: 0, warnings: 12, date: '2026-12-22T10:00:00+00:00' } };
DERIVATIVE.summary = NESTED.summary;
Object.assign(DATASET, { baseParentType: 'collection', baseParentId: 'c1', parentCollection: 'collection' });
Object.assign(NESTED, { baseParentType: 'collection', baseParentId: 'c1' });

function serve(girder, data = matrix(12)) {
    Object.assign(girder.routes, {
        'bids_import/datasets': [DATASET, DERIVATIVE, NESTED],
        'folder/dv': { _id: 'dv', name: 'derivatives', parentId: 'd1', parentCollection: 'folder' },
        'bids_hive/dataset/d1/matrix': data,
        'bids_import/dataset/d1/validation': VALIDATION,
        'bids_import/dataset/d2/validation': {},
        'folder/d1': DATASET,
        folder: (request) => {
            const q = new URL(request.url()).searchParams;
            const lists = { d1: q.get('name') === 'derivatives' ? [{ _id: 'dv', name: 'derivatives' }] : [],
                dv: [NESTED], d3: [{ _id: 's', name: 'sub-01' }] };
            return { json: lists[q.get('parentId')] ?? [] };
        },
        item: [],
        'bids_hive/tools': {},
        'folder/u0': { _id: 'u0', parentId: 's1' },
        'folder/u0/rootpath': [],
        'bids_hive/folder/u0/jobs': [],
        'bids_hive/session/u0/results': { diadema: {} },
        'bids_import/dataset/d1': { present: true, isDerivative: false, ...DATASET.bids },
    });
}

test.beforeEach(async ({ page }) => signedIn(page));

test('datasets list: columns, search and type filter', async ({ page, girder }) => {
    serve(girder);
    await page.goto('');
    const row = page.getByRole('row', { name: /Synthetic BIDS/ });
    await expect(row).toContainText('anat, func');
    await expect(row).toContainText('84.0 GB');
    await expect(row).toContainText('0 errors, 12 warnings');
    await expect(row).toContainText('Private');
    await shot(page, 'datasets-desktop');
    await expect(page.getByText('1 nested derivative hidden')).toBeVisible();
    await expect(page.getByRole('link', { name: 'BIDS validation' })).toHaveCount(0);
    await page.getByRole('checkbox', { name: 'Show nested derivatives' }).check();
    await expect(page).toHaveURL(/nested=1/);
    await expect(page.getByRole('link', { name: 'BIDS validation' })).toBeVisible();
    await page.getByRole('checkbox', { name: 'Show nested derivatives' }).uncheck();
    await expect(page.getByRole('link', { name: 'BIDS validation' })).toHaveCount(0);
    await page.getByLabel('Type').selectOption('derivative');
    await expect(page).toHaveURL(/type=derivative/);
    await expect(page.getByRole('row')).toHaveCount(2);
    await page.getByLabel('Type').selectOption('');
    await page.getByLabel('Search by name').fill('bids');
    await expect(page.getByRole('row')).toHaveCount(2);
    await expect(page.getByRole('link', { name: 'Browse collections' })).toBeVisible();
});

test('dataset page: header, totals, cite, panel', async ({ page, girder }) => {
    serve(girder, matrix(12, { mixedSubjects: [{ subject: 'sub-09', folders: ['anat'] }] }));
    await page.goto('#/folder/d1');
    await expect(page.getByRole('heading', { name: 'Synthetic BIDS' })).toBeVisible();
    await expect(page.locator('.ng-facts')).toContainText('6 subjects');
    await expect(page.locator('.ng-facts')).toContainText('BIDS Validator: 0 errors, 12 warnings (22 Dec 2026)');
    await expect(page.locator('.ng-facts')).toContainText('license: not specified');
    await expect(page.getByText('Your access: edit')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Upload derivative' })).toBeEnabled();
    await expect(page.getByRole('button', { name: 'Download (in development)' })).toBeDisabled();
    await expect(page.getByRole('alert')).toContainText('sub-09 (anat)');
    await page.getByText('Derivatives (1)').click();
    await expect(page.getByRole('row', { name: /bids-validator/ })).toContainText('bids-validator 2.0');
    await expect(page.getByRole('row', { name: /bids-validator/ }).getByRole('cell').last()).toHaveText('1');
    await shot(page, 'derivatives-desktop');
    await page.getByText('Derivatives (1)').click();
    await expect(page.getByRole('button', { name: /MRIQC/ })).toContainText('8/12 completed, 2 failed');
    await expect(page.locator('.ng-units tbody tr', { hasText: 'sub-01' }).first()).toContainText('bold×3');
    await expect(page.getByTitle('Waiting: Waiting for a worker').first()).toBeVisible();
    await shot(page, 'dataset-desktop');
    await page.getByRole('button', { name: 'Citation & license' }).click();
    await expect(page.getByText('doi:10.0000/synthetic')).toBeVisible();
    await expect(page.getByText('Not specified', { exact: true })).toHaveCount(2);
    await page.keyboard.press('Escape');

    await page.getByRole('link', { name: 'sub-01' }).first().click();
    await expect(page).toHaveURL(/unit=u0/);
    const panel = page.getByRole('complementary', { name: 'Session details' });
    await expect(panel).toContainText('No files you can read');
    await page.reload();
    await expect(panel.getByRole('heading', { level: 2 })).toHaveText('sub-01 / ses-1');
    await shot(page, 'panel-desktop');
    await panel.getByRole('button', { name: 'Close details' }).click();
    await expect(page).not.toHaveURL(/unit=/);
});

test('filters come from the URL; status menu; pasted labels', async ({ page, girder }) => {
    serve(girder);
    await page.goto('#/folder/d1?s.mriqc=failed');
    await expect(page.getByText('2 of 12 sessions')).toBeVisible();
    await expect(page.getByText('Only failed')).toBeVisible();
    await page.getByRole('button', { name: /MRIQC/ }).click();
    await page.getByText('Any status').click();
    await expect(page.getByText('12 of 12 sessions')).toBeVisible();
    await page.getByLabel('Filter by subject or session ID (paste a list)').fill('sub-01\nsub-02, sub-99');
    await expect(page.getByText('4 of 12 sessions')).toBeVisible();
    await expect(page.getByText('Not in this dataset: sub-99')).toBeVisible();
    await expect(page).toHaveURL(/q=sub-01/);
    await page.getByRole('button', { name: 'Clear filters' }).click();
    await expect(page.getByText('12 of 12 sessions')).toBeVisible();
    await page.getByRole('combobox', { name: /Datatype/ }).selectOption('-func');
    await expect(page.getByText('6 of 12 sessions')).toBeVisible();
    await page.getByRole('combobox', { name: /Datatype/ }).selectOption('');
    await page.getByRole('checkbox', { name: 'Failed or waiting only' }).check();
    await expect(page).toHaveURL(/attention=1/);
    await expect(page.getByText('4 of 12 sessions')).toBeVisible();
});

test('selection with Shift is kept across filters; TSV export', async ({ page, girder }) => {
    serve(girder);
    await page.goto('#/folder/d1');
    const boxes = page.locator('.ng-pick');
    await boxes.nth(1).click();
    await boxes.nth(4).click({ modifiers: ['Shift'] });
    await expect(page.getByText('4 selected', { exact: true })).toBeVisible();
    await page.getByLabel('Filter by subject or session ID (paste a list)').fill('sub-01');
    await expect(page.getByText('4 selected (3 hidden by filters)')).toBeVisible();
    const [download] = await Promise.all([page.waitForEvent('download'),
        page.getByRole('button', { name: 'Export 4 selected (TSV)' }).click()]);
    expect(download.url()).toMatch(/^blob:/);
    const lines = (await readFile(await download.path(), 'utf8')).trim().split('\n');
    expect(lines).toHaveLength(5);
    expect(lines[0]).toBe('subject\tsession\tdatatypes\tmriqc\tfreesurfer\tlstai');
    await page.getByRole('button', { name: 'Select all filtered (2)' }).click();
    await expect(page.getByText('5 selected (3 hidden by filters)')).toBeVisible();
    await page.getByRole('button', { name: 'Clear selection' }).click();
    await expect(page.getByRole('button', { name: 'Export session table (TSV)' })).toBeVisible();
});

test('1000 rows are virtualized, with a fixed header', async ({ page, girder }) => {
    serve(girder, matrix(1000));
    await page.goto('#/folder/d1');
    await expect(page.getByText('1000 of 1000 sessions')).toBeVisible();
    expect(await page.locator('.ng-pick').count()).toBeLessThan(80);
    const scroller = page.locator('.ng-units .v-table__wrapper');
    const started = Date.now();
    await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight));
    await expect(page.getByRole('link', { name: 'sub-500' }).last()).toBeVisible();
    console.log(`scroll to the last of 1000 rows: ${Date.now() - started} ms`);
    await expect(page.getByRole('button', { name: /MRIQC/ })).toBeInViewport();
    // le righe distanziatrici non aggiungono altezza: 1000 righe da 40 px piu' l'intestazione
    expect(await scroller.evaluate((el) => el.scrollHeight)).toBeLessThanOrEqual(1000 * 40 + 70);
    const [from, filtered] = [Date.now(), page.getByText('200 of 1000 sessions')];
    await page.getByRole('button', { name: /MRIQC/ }).click();
    await page.getByText('Failed (200)').click();
    await expect(filtered).toBeVisible();
    console.log(`filter 1000 rows: ${Date.now() - from} ms`);
});

test('403 shows the server message and a way out', async ({ page, girder }) => {
    girder.routes['folder/d1'] = () => ({ status: 403, json: { message: 'Read access denied for folder d1.' } });
    girder.routes['bids_import/dataset/d1'] = () => ({ status: 403, json: { message: 'Read access denied.' } });
    await page.goto('#/folder/d1');
    await expect(page.getByRole('heading', { name: 'You can’t open this folder' })).toBeVisible();
    await expect(page.getByRole('alert')).toContainText('Read access denied');
});

test.describe('390px', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('list and matrix scroll inside, not the page', async ({ page, girder }) => {
        serve(girder);
        await page.goto('');
        await expect(page.getByRole('row', { name: /Synthetic BIDS/ })).toContainText('84.0 GB');
        expect(await overflow(page)).toBeLessThanOrEqual(0);
        await shot(page, 'datasets-390');
        await page.goto('#/folder/d1');
        await expect(page.locator('.ng-units .ng-pick').first()).toBeVisible();
        expect(await overflow(page)).toBeLessThanOrEqual(0);
        await shot(page, 'dataset-390');
        await page.getByRole('link', { name: 'sub-01' }).first().click();
        await shot(page, 'panel-390');
        expect(await overflow(page)).toBeLessThanOrEqual(0);
    });
});

test('rows say where they are; validation issues open by code, from the list and the page', async ({ page, girder }) => {
    serve(girder);
    await page.goto('#/datasets?nested=1');
    await expect(page.getByRole('row', { name: /BIDS validation/ }))
        .toContainText('Synthetic study A / derivative of Synthetic BIDS');
    await page.getByRole('button', { name: '0 errors, 12 warnings: show issues of Synthetic BIDS' }).click();
    const dialog = page.getByRole('dialog', { name: 'BIDS Validator issues of Synthetic BIDS' });
    await expect(dialog.getByRole('listitem')).toHaveCount(2);
    await expect(dialog.getByRole('listitem').first()).toContainText('warning SIDECAR_KEY_RECOMMENDED × 11');
    await shot(page, 'validation-issues');
    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();
    await page.goto('#/folder/d1');
    await page.getByRole('button', { name: /show issues of Synthetic BIDS/ }).click();
    await expect(dialog).toContainText('derivatives/bids-validator/reports');
    await dialog.getByRole('button', { name: 'Close' }).click();
});

test('a different ?q= in the same tab updates the filter', async ({ page, girder }) => {
    serve(girder);
    const field = page.getByLabel('Filter by subject or session ID (paste a list)');
    await page.goto('#/folder/d1?q=01');
    await expect(page.getByText('2 of 12 sessions')).toBeVisible();
    await page.goto('#/folder/d1?q=sub-02,03');
    await expect(page.getByText('4 of 12 sessions')).toBeVisible();
    await expect(field).toHaveValue('sub-02,03');
    await page.goto('#/datasets?q=zzz');
    await expect(page.getByText('No dataset matches')).toBeVisible();
    await page.goto('#/datasets?q=bids');
    await expect(page.getByRole('row', { name: /Synthetic BIDS/ })).toBeVisible();
    await expect(page.getByLabel('Search by name')).toHaveValue('bids');
});

test('a derivative page links the raw dataset and lists its files', async ({ page, girder }) => {
    serve(girder);
    Object.assign(girder.routes, {
        'folder/d3': { ...NESTED, _accessLevel: 0 },
        'bids_import/dataset/d3': { present: true, isDerivative: true, ...NESTED.bids },
        'bids_import/dataset/d3/validation': {},
        folder: (request) => ({ json: new URL(request.url()).searchParams.get('parentId') === 'd3'
            ? [{ _id: 's', name: 'reports' }] : [] }),
        item: (request) => ({ json: new URL(request.url()).searchParams.get('folderId') === 's'
            ? [{ _id: 'i2', name: 'report.json', size: 10 }]
            : [{ _id: 'i1', name: 'dataset_description.json', size: 100 }] }),
    });
    await page.goto('#/folder/d3');
    const files = page.getByRole('region', { name: 'Files' });
    await expect(files).toContainText('dataset_description.json');
    await files.getByText('reports/').click();
    await expect(files.getByRole('link', { name: 'Download report.json' }))
        .toHaveAttribute('href', '/api/v1/item/i2/download');
    await shot(page, 'derivative-page');
    await expect(page.getByRole('link', { name: 'Synthetic BIDS' })).toHaveAttribute('href', /folder\/d1$/);
});

test('about tab: description with safe links, participant aggregates, README, validator and re-read', async ({ page, girder }) => {
    serve(girder);
    const posts = [];
    let status = {};
    Object.assign(girder.routes, {
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: {
            Name: 'Synthetic BIDS', BIDSVersion: '1.9.0', Authors: ['A. Synthetic', 'B. Made-up'],
            ReferencesAndLinks: ['https://example.org/paper', 'javascript:alert(1)', '<img src=x onerror=alert(1)>'],
            GeneratedBy: [{ Name: 'synth', Version: '1.0' }], SourceDatasets: [{ DOI: '10.1234/abc' }] },
        participants: { count: 6, columns: [{ name: 'age', kind: 'numeric', median: 30, q1: 25, q3: 40, n: 6 },
            { name: 'sex', kind: 'categorical', counts: { F: 4, M: 2 } }] } },
        item: (request) => ({ json: new URL(request.url()).searchParams.get('folderId') === 'd1'
            ? [{ _id: 'r', name: 'README', size: 20 }, { _id: 'c', name: 'CHANGES', size: 1e7 }] : [] }),
        'item/r/files': [{ _id: 'rf' }],
        'file/rf/download': () => ({ contentType: 'text/plain', body: '# <b>plain</b>' }),
        'bids_hive/tools': { 'bids-validator': {} },
        'bids_import/dataset/d1/validation': () => ({ json: status }),
        'bids_import/dataset/d1/validate': () => { posts.push('run'); status = { status: 'queued' }; return { json: {} }; },
        'bids_import/dataset/d1/validate/cancel': () => {
            posts.push('cancel');
            status = { status: 'cancelled' };
            return { json: {} };
        },
    });
    girder.routes['bids_import/dataset/d1/index'] = () => ({ status: 403, json: { message: 'Write access denied.' } });
    await page.goto('#/folder/d1');
    await page.getByRole('tab', { name: 'About this dataset' }).click();
    const info = page.locator('.ng-info');
    await expect(info).toContainText('A. Synthetic, B. Made-up');
    await expect(info).toContainText('javascript:alert(1)');
    await expect(info.locator('a[href^="javascript"], img')).toHaveCount(0);
    await expect(info.getByRole('link', { name: 'doi:10.1234/abc' })).toHaveAttribute('href', 'https://doi.org/10.1234/abc');
    await expect(info).toContainText('median · IQR 25–40');
    await expect(info.locator('pre')).toHaveText('# <b>plain</b>');
    await expect(info).toContainText('Too large to show here');
    await shot(page, 'about-desktop');
    await info.getByRole('button', { name: 'Run BIDS Validator' }).click();
    await expect(info).toContainText('Queued.');
    await info.getByRole('button', { name: 'Cancel' }).click();
    await expect(info).toContainText('Cancelled.');
    expect(posts).toEqual(['run', 'cancel']);
    await info.getByRole('button', { name: 'Re-read files' }).click();
    await expect(info.getByRole('alert')).toContainText('Write access denied.');
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await shot(page, 'about-390');
    girder.consoleErrors.length = 0;
});
