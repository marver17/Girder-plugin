/** Tappa 4: lancio in batch dalla matrice, monitor con annullamento, coorte. Dati inventati. */
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const MANIFEST = { tool: 'freesurfer', name: 'FreeSurfer', level: 'session', inputs: { mode: 'roles',
    roles: { t1w: { modalities: ['T1w'], min: 1, max: 1, flag: '-i' } } },
    params: { openmpThreads: { type: 'integer', label: 'OpenMP threads', default: 4, min: 1, max: 32 } } };
const unit = (n) => ({ id: `u${n}`, subject: `sub-0${n}`, session: 'ses-1', datatypes: { anat: { T1w: 1 } },
    sizeBytes: 1e6, status: {} });
const target = (n, status = null) => ({ folder_id: `u${n}`, subject_label: `sub-0${n}`, session_label: 'ses-1',
    path: `sub-0${n}/ses-1`, nifti_count: 1, status });
const TARGETS = { max_targets: 200, warnings: [], targets: [target(1), target(2), target(3, 'running')] };

test.beforeEach(async ({ page }) => signedIn(page));

function batchRoutes(girder, posts) {
    let cancelled = false;
    Object.assign(girder.routes, {
        'bids_hive/tools': { freesurfer: MANIFEST },
        'bids_hive/batch/targets': TARGETS,
        'bids_hive/batch/run/freesurfer': (request) => {
            const body = JSON.parse(request.postData());
            posts.push(body);
            if (body.dryRun) {
                return { json: { dryRun: true, wouldQueue: 2, wouldSkip: 0, variant: 'ab', effective: {},
                    targets: body.targets.map((t) => ({ ...t, dispatch: 'would_queue',
                        folder: 'derivatives/freesurfer-ab',
                        selected: [{ role: 't1w', files: ['synthetic_T1w.nii.gz'] }] })) } };
            }
            return { json: { batch_id: 'b1', queued: 1, skipped: 1, failed: 0, targets: [
                { folderId: 'u1', path: 'sub-01/ses-1', dispatch: 'queued' },
                { folderId: 'u2', path: 'sub-02/ses-1', dispatch: 'skipped', message: 'no T1w image' }] } };
        },
        'bids_hive/batch': [{ batch_id: 'b1', tool: 'freesurfer', root_folder_id: 'd1', root_folder_name: 'Synthetic',
            created: '2026-12-27T10:00:00+00:00', targets_count: 2 }],
        'bids_hive/batch/b1/status': () => ({ json: { batch_id: 'b1', tool: 'freesurfer', root_folder_id: 'd1',
            root_folder_name: 'Synthetic', created: '2026-12-27T10:00:00+00:00', done: cancelled,
            summary: { [cancelled ? 'cancelled' : 'running']: 1, error: 1, total: 2 }, notAccessible: 0,
            targets: [
                { folderId: 'u1', path: 'sub-01/ses-1', status: cancelled ? 'cancelled' : 'running', jobId: 'j1',
                    progress: { message: 'recon-all', current: 1, total: 4 } },
                { folderId: 'u2', path: 'sub-02/ses-1', status: 'error', jobId: 'j2', message: null }] } }),
        'bids_hive/batch/b1/cancel': () => {
            cancelled = true;
            return { json: { cancelled: 1, skipped: 1,
                details: { skipped: [{ folderId: 'u2', reason: 'not part of this batch' }] } } };
        },
    });
}

test('batch from the session table: dry-run, confirm, outcome, monitor, cancel', async ({ page, girder }) => {
    const posts = [];
    batchRoutes(girder, posts);
    Object.assign(girder.routes, {
        'folder/d1': { _id: 'd1', name: 'ds', _accessLevel: 1, public: false },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        folder: [],
        item: [],
        'bids_hive/dataset/d1/matrix': { dataset: { id: 'd1', subjects: 3, sessions: 3, datatypes: { anat: 3 },
            sizeBytes: 3e6 }, tools: [{ id: 'freesurfer', title: 'FreeSurfer' }], units: [unit(1), unit(2), unit(3)],
        mixedSubjects: [], totals: { freesurfer: { completed: 0, failed: 0, running: 0, queued: 0, none: 3 } } },
    });
    await page.goto('#/folder/d1');
    await page.getByRole('button', { name: 'Run a pipeline on all 3…' }).click();
    const panel = page.getByRole('region', { name: 'Run a pipeline on several sessions' });
    await page.getByRole('dialog', { name: 'Choose a tool' }).getByRole('button', { name: 'FreeSurfer' }).click();
    await expect(panel).toContainText('2 sessions selected (limit 200 per batch). 1 already queued or running');
    await panel.getByLabel('OpenMP threads').fill('8');
    await panel.getByRole('button', { name: 'Review and run' }).click();
    const confirm = panel.getByRole('alertdialog');
    await expect(confirm).toContainText('2 sessions to launch.');
    await expect(confirm).toContainText('Sessions to run: 2, skipped: 0');
    await expect(confirm).toContainText('Parameters: tool defaults');
    await expect(confirm).toContainText('sub-02/ses-1: T1w: synthetic_T1w.nii.gz');
    await expect(confirm).toContainText('will run: sub-01/ses-1, sub-02/ses-1');
    await expect(confirm.getByLabel('Command')).toContainText('girder-bids run freesurfer u1 --openmpThreads 8');
    await page.screenshot({ path: `${DIR}/t4-confirm.png` });
    expect(posts).toHaveLength(1);
    await confirm.getByRole('button', { name: 'Confirm run' }).click();
    await expect(panel).toContainText('1 job queued, 1 skipped');
    await expect(panel).toContainText('no T1w image');
    expect(posts[1]).toMatchObject({ rootFolderId: 'd1', skipCompleted: true, force: false,
        params: { openmpThreads: 8 }, targets: [{ folderId: 'u1' }, { folderId: 'u2' }] });
    expect(posts[1].dryRun).toBeUndefined();

    await page.getByRole('tab', { name: 'Batches' }).click();
    const monitor = page.getByRole('region', { name: 'Batch progress' });
    await expect(monitor).toContainText('1 of 2 finished. 1 Running · 1 Failed');
    await expect(monitor).toContainText('recon-all · 25%');
    await expect(monitor.getByRole('link', { name: 'sub-02/ses-1' }).first())
        .toHaveAttribute('href', '#/folder/d1?unit=u2');
    await page.screenshot({ path: `${DIR}/t4-monitor.png`, fullPage: true });
    await monitor.getByRole('button', { name: 'Cancel batch…' }).click();
    await monitor.getByRole('button', { name: 'Cancel the jobs' }).click();
    await expect(monitor).toContainText('1 job cancelled; 1 skipped: not part of this batch.');
    await expect(monitor).toContainText('2 of 2 finished');
    await expect(monitor).not.toContainText('recon-all · 25%');
});

test('a confirmation never outlives the pipeline or the parameters it was computed for', async ({ page, girder }) => {
    const posts = [];
    batchRoutes(girder, posts);
    let release;
    const held = new Promise((resolve) => {
        release = resolve;
    });
    let asked = 0;
    await page.route('**/api/v1/bids_hive/batch/run/mriqc', async (route) => {
        posts.push(JSON.parse(route.request().postData()));
        asked++;
        await held;
        await route.fulfill({ json: { wouldQueue: 2, wouldSkip: 0, targets: [] } });
    });
    Object.assign(girder.routes, {
        'bids_hive/cohort': { total: 1, sessions: 1, columns: ['sub', 'sessionFolderId', 'rootId'],
            rows: [{ sub: 'sub-01', sessionFolderId: 'u1', rootId: 'd1', itemId: 'i1' }] },
        'bids_hive/cohort/datasets': { datasets: [] },
        'bids_hive/cohort/saved': [],
        'folder/d1': { _id: 'd1', name: 'ds' },
    });
    await page.goto('#/bids_hive/cohort');
    await page.getByRole('button', { name: 'Review launch…' }).click();
    const panel = page.getByRole('region', { name: 'Run a pipeline on several sessions' });
    const change = async (name) => {
        await panel.getByRole('button', { name: 'Change tool…' }).click();
        await page.getByRole('dialog', { name: 'Choose a tool' }).getByRole('button', { name }).click();
    };
    const confirm = panel.getByRole('alertdialog');
    await panel.getByRole('button', { name: 'Review and run' }).click();
    await expect.poll(() => asked).toBe(1);
    await change('FreeSurfer');
    release();
    await expect(panel.getByRole('button', { name: 'Review and run' })).toBeEnabled();
    await expect(confirm).toHaveCount(0);
    await panel.getByRole('button', { name: 'Review and run' }).click();
    await expect(confirm).toBeVisible();
    await panel.getByLabel('OpenMP threads').fill('2');
    await expect(confirm).toHaveCount(0);
    await panel.getByRole('button', { name: 'Review and run' }).click();
    await expect(confirm).toBeVisible();
    await change('MRIQC');
    await expect(confirm).toHaveCount(0);
    expect(posts.every((p) => p.dryRun)).toBe(true);
});

test('cross-dataset table: filters in the URL, sorting, export links, saved cohort, launch', async ({ page, girder }) => {
    const posts = [];
    const searches = [];
    batchRoutes(girder, posts);
    const row = (n, rootId, dataset) => ({ dataset, rootId, sub: `sub-0${n}`, ses: 'ses-1', suffix: 'T1w', age: 90,
        sex: 'F', group: null, itemId: `i${n}`, sessionFolderId: `u${n}`, status_freesurfer: 'none' });
    let rows = [row(1, 'd1', 'Alpha'), row(2, 'd2', 'Beta')];
    Object.assign(girder.routes, {
        'bids_hive/cohort': (request) => {
            const q = new URL(request.url()).searchParams;
            searches.push(Object.fromEntries(q));
            const found = q.get('rootId') ? [row(1, 'd1', 'Alpha'), row(2, 'd1', 'Alpha')] : rows;
            return { json: { total: found.length, sessions: found.length, rows: found,
                columns: ['dataset', 'rootId', 'sub', 'ses', 'suffix', 'itemId', 'sessionFolderId', 'age', 'sex',
                    'group', 'status_freesurfer'] } };
        },
        'bids_hive/cohort/datasets': { datasets: [{ id: 'd1', name: 'Alpha', parent: null }] },
        'bids_hive/cohort/saved': (request) => (request.method() === 'POST'
            ? { status: 400, json: { message: 'The cohort is empty.' } } : { json: [] }),
    });
    await page.goto('#/bids_hive/cohort');
    await expect(page.getByRole('status').first()).toContainText('2 images');
    await expect(page.getByRole('cell', { name: '90+' }).first()).toBeVisible();
    await page.getByLabel('Sex', { exact: true }).fill('F');
    await expect(page).toHaveURL(/sex=F/);
    await expect.poll(() => searches.at(-1).sex).toBe('F');
    await page.getByRole('button', { name: 'Subject', exact: true }).click();
    await expect.poll(() => searches.at(-1).sortdir).toBe('-1');
    await expect(page.getByRole('link', { name: 'Export CSV' }))
        .toHaveAttribute('href', '/api/v1/bids_hive/cohort/export?sex=F&format=csv');

    await page.getByRole('button', { name: 'Review launch…' }).click();
    await expect(page.getByText('Sessions come from 2 datasets')).toBeVisible();
    await page.getByLabel('Show all columns').check();
    const dataset = page.getByRole('combobox', { name: /^Dataset/ });
    await dataset.focus();
    await dataset.selectOption('d1');
    await expect(page).toHaveURL(/cohort\/d1\?sex=F/);
    // la pagina non si ricrea: ordinamento, colonne e focus restano
    await expect.poll(() => searches.at(-1).rootId).toBe('d1');
    expect(searches.at(-1).sortdir).toBe('-1');
    await expect(page.getByLabel('Show all columns')).toBeChecked();
    await expect(dataset).toBeFocused();
    await expect(page.getByLabel('Sex', { exact: true })).toHaveValue('F');
    await page.getByRole('button', { name: 'Review launch…' }).click();
    const panel = page.getByRole('region', { name: 'Run a pipeline on several sessions' });
    await expect(panel).toContainText('2 sessions selected');
    await page.screenshot({ path: `${DIR}/t4-cohort.png`, fullPage: true });

    await page.getByText('Saved cohorts (0)').click();
    await page.getByLabel('Cohort name').fill('synthetic');
    await page.getByRole('button', { name: 'Save cohort' }).click();
    await expect(page.getByRole('alert')).toContainText('The cohort is empty.');
    await page.setViewportSize({ width: 390, height: 800 });
    const wide = await page.evaluate(() => [...document.querySelectorAll('main *')]
        .filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.v-table__wrapper'))
        .map((e) => e.tagName + '.' + e.className).slice(0, 8));
    expect(wide).toEqual([]);
});
