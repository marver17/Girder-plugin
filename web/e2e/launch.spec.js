/** Tappa 2: lancio dal pannello, conferma dal dry-run, avanzamento, annullamento, risultati. Dati inventati. */
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const MANIFEST = { tool: 'freesurfer', name: 'FreeSurfer', level: 'session', inputs: { mode: 'roles',
    roles: { t1w: { modalities: ['T1w'], min: 1, max: 1, flag: '-i' } } },
    params: { openmpThreads: { type: 'integer', label: 'OpenMP threads', default: 4, min: 1, max: 32 },
        mprage: { type: 'boolean', label: 'MPRAGE protocol' } },
    display: [{ widget: 'metrics', title: 'Synthetic volumes', fields: [{ key: 'etiv', label: 'eTIV', unit: 'mm3' }] }] };

test.beforeEach(async ({ page }) => signedIn(page));

test('run with dry-run and confirm, follow, cancel; server message on refusal', async ({ page, girder }) => {
    test.setTimeout(60000);
    const posts = [];
    let status = {};
    const unit = () => ({ id: 'u0', subject: 'sub-01', session: 'ses-1', datatypes: { anat: { T1w: 1 } },
        sizeBytes: 3e9, status });
    Object.assign(girder.routes, {
        'folder/d1': { _id: 'd1', name: 'ds', _accessLevel: 1, public: false },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        folder: [],
        item: [],
        'bids_hive/tools': { freesurfer: MANIFEST },
        'bids_hive/dataset/d1/matrix': () => ({ json: {
            dataset: { id: 'd1', subjects: 1, sessions: 1, datatypes: { anat: 1 }, sizeBytes: 3e9 },
            tools: [{ id: 'freesurfer', title: 'FreeSurfer' }], units: [unit()], mixedSubjects: [],
            totals: { freesurfer: { completed: 0, failed: 0, running: 0, queued: 0, none: 1 } } } }),
        'folder/u0': { _id: 'u0', parentId: 's1' },
        'folder/u0/rootpath': [],
        'bids_hive/folder/u0/jobs': [],
        'bids_hive/session/u0/results': () => ({ json: { diadema: status.freesurfer ? { freesurfer: { job_id: 'j1' } } : {} } }),
        'job/j1': () => ({ json: { _id: 'j1', progress: { message: 'recon-all', current: 1, total: 4 }, log: [] } }),
        'bids_hive/session/u0/files': { files: [{ file_id: 't1', name: 'sub-01_ses-1_T1w.nii.gz', modality: 'T1w' }] },
        'bids_hive/session/u0/participant_label': { label: '01' },
        'bids_hive/session/u0/run/freesurfer': (request) => {
            const body = new URLSearchParams(request.postData());
            posts.push(Object.fromEntries(body));
            if (body.get('dryRun') === 'true') {
                return { json: { dryRun: true, folder: 'derivatives/freesurfer-ab', variant: 'ab',
                    effective: { openmpThreads: 8 }, existing: null, legacy: null,
                    selected: [{ role: 't1w', files: ['sub-01_ses-1_T1w.nii.gz'] }] } };
            }
            status = { freesurfer: { status: 'running' } };
            return { json: { job_id: 'j1', folder: 'derivatives/freesurfer-ab' } };
        },
        'bids_hive/session/u0/cancel/freesurfer': () => ({ status: 403,
            json: { message: 'Write access denied for the session folder.' } }),
    });
    await page.goto('#/folder/d1?unit=u0');
    const panel = page.getByRole('complementary', { name: 'Session details' });
    await expect(panel.getByRole('button', { name: 'Download session (3.0 GB)' })).toBeVisible();
    await panel.getByRole('button', { name: 'Run a tool' }).click();
    await page.getByRole('dialog', { name: 'Choose a tool' }).getByRole('button', { name: 'FreeSurfer' }).click();
    await expect(panel.getByLabel('T1w image (required)')).toHaveValue('t1');
    await panel.getByLabel('OpenMP threads').fill('8');
    await panel.getByRole('button', { name: 'Review and run' }).click();
    const confirm = panel.getByRole('alertdialog');
    await expect(confirm).toContainText('Destination: derivatives/freesurfer-ab');
    await expect(confirm).toContainText('T1w: sub-01_ses-1_T1w.nii.gz');
    await expect(confirm.getByLabel('Command')).toContainText('girder-bids run freesurfer u0 --openmpThreads 8 --t1w t1');
    await page.screenshot({ path: `${DIR}/t2-confirm.png` });
    expect(posts).toHaveLength(1);
    await confirm.getByRole('button', { name: 'Confirm run' }).click();
    await expect(panel).toContainText('recon-all · 25%');
    expect(posts[1]).toMatchObject({ openmpThreads: '8', mprage: 'false', t1wFileId: 't1' });
    expect(posts[1].dryRun).toBeUndefined();
    await page.screenshot({ path: `${DIR}/t2-running.png` });
    await panel.getByRole('button', { name: 'Cancel FreeSurfer (recon-all)' }).click();
    const cancel = page.waitForRequest((r) => r.url().endsWith('/cancel/freesurfer'));
    await panel.getByRole('button', { name: 'Cancel the run', exact: true }).click();
    expect((await cancel).postData()).toBe('jobId=j1');
    await expect(panel.getByRole('alert')).toContainText('Write access denied for the session folder.');
    // la tabella si rilegge da sola finche' qualcosa gira
    status = { freesurfer: { status: 'completed' } };
    await expect(panel.getByRole('button', { name: 'Run FreeSurfer (recon-all)' })).toBeVisible({ timeout: 15000 });
    girder.consoleErrors.length = 0;
});

test('users not enabled to launch see why, and no Run button', async ({ page, girder }) => {
    Object.assign(girder.routes, {
        'folder/d1': { _id: 'd1', name: 'ds', _accessLevel: 0, public: false },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        folder: [],
        item: [],
        'bids_hive/widget_settings': { can_launch: false },
        'bids_hive/dataset/d1/matrix': { dataset: { id: 'd1', subjects: 1, sessions: 1, datatypes: {}, sizeBytes: 1 },
            tools: [], units: [{ id: 'u0', subject: 'sub-01', session: 'ses-1', datatypes: {}, sizeBytes: 1, status: {} }],
            mixedSubjects: [], totals: {} },
        'folder/u0': { _id: 'u0', parentId: 's1' },
        'folder/u0/rootpath': [],
        'bids_hive/folder/u0/jobs': [],
        'bids_hive/session/u0/results': { diadema: {} },
    });
    await page.goto('#/folder/d1?unit=u0');
    await expect(page.getByText('Running tools is restricted')).toBeVisible();
    await expect(page.getByRole('button', { name: /^Run / })).toHaveCount(0);
});

test('jobs: list, waiting reason, cancel with confirm, detail with log', async ({ page, girder }) => {
    const job = { _id: 'j1', title: 'MRIQC – sub-01 / ses-1', type: 'diadema_mriqc', status: 1,
        created: '2026-12-27T10:00:00Z', updated: '2026-12-27T10:00:00Z', progress: { message: 'Waiting for a worker' } };
    let status = 1;
    Object.assign(girder.routes, {
        job: () => ({ json: [{ ...job, status }] }),
        'job/j1': () => ({ json: { ...job, status, log: ['\u001b[32msynthetic line\u001b[0m\n'] } }),
        'job/j1/cancel': () => {
            status = 5;
            return { json: {} };
        },
    });
    await page.goto('#/jobs/user/u1');
    await expect(page.getByRole('heading', { name: 'Your jobs' })).toBeVisible();
    await expect(page.getByRole('row', { name: /MRIQC/ })).toContainText('Waiting for a worker');
    await page.screenshot({ path: `${DIR}/t2-jobs.png` });
    await page.getByRole('button', { name: `Cancel ${job.title}` }).click();
    await page.getByRole('button', { name: 'Cancel the job' }).click();
    await expect(page.getByRole('row', { name: /MRIQC/ })).toContainText('Cancelled');
    await page.getByRole('link', { name: job.title }).click();
    await expect(page.getByLabel('Job log')).toHaveText('synthetic line');
});

test('no image selected: MRIQC cannot run', async ({ page, girder }) => {
    Object.assign(girder.routes, {
        'folder/d1': { _id: 'd1', name: 'ds', _accessLevel: 1, public: false },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        folder: [],
        item: [],
        'bids_hive/dataset/d1/matrix': { dataset: { id: 'd1', subjects: 1, sessions: 1, datatypes: {}, sizeBytes: 1 },
            tools: [], units: [{ id: 'u0', subject: 'sub-01', session: 'ses-1', datatypes: { anat: { T1w: 1 } }, sizeBytes: 1, status: {} }],
            mixedSubjects: [], totals: {} },
        'folder/u0': { _id: 'u0', parentId: 's1' },
        'folder/u0/rootpath': [],
        'bids_hive/folder/u0/jobs': [],
        'bids_hive/session/u0/results': { diadema: {} },
        'bids_hive/session/u0/files': { files: [{ file_id: 't1', name: 'sub-01_ses-1_T1w.nii.gz', modality: 'T1w' },
            { file_id: 'f1', name: 'sub-01_ses-1_FLAIR.nii.gz', modality: 'FLAIR' }] },
        'bids_hive/tools': { mriqc: { tool: 'mriqc', name: 'MRIQC', level: 'session',
            inputs: { mode: 'all_matching', modalities: ['T1w', 'T2w', 'bold', 'dwi'] },
            params: { fd_thres: { type: 'float', label: 'FD threshold (mm)', flag: '--fd_thres', optional: true } } } },
        'bids_hive/session/u0/participant_label': { label: '01' },
    });
    await page.goto('#/folder/d1?unit=u0');
    await page.getByRole('button', { name: 'Run a tool' }).click();
    await page.getByRole('dialog', { name: 'Choose a tool' }).getByRole('button', { name: 'MRIQC' }).click();
    const flair = page.getByRole('checkbox', { name: /FLAIR\.nii/ });
    await expect(flair).toBeDisabled();
    await expect(flair).not.toBeChecked();
    await expect(page.getByText('FLAIR is not accepted. MRIQC accepts T1w, T2w, bold, dwi.')).toBeVisible();
    await expect(page.getByLabel('FD threshold (mm) --fd_thres')).toBeVisible();
    await page.screenshot({ path: `${DIR}/t7-mriqc.png` });
    await page.getByRole('checkbox', { name: /T1w\.nii/ }).uncheck();
    await expect(page.getByRole('button', { name: 'Run MRIQC' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Review and run' })).toBeDisabled();
    await expect(page.getByText('Select at least one image.')).toBeVisible();
});

test('jobs: a refusal stops the polling and offers to try again', async ({ page, girder }) => {
    let calls = 0;
    girder.routes.job = () => {
        calls++;
        return { status: 403, json: { message: 'Read access denied for jobs.' } };
    };
    await page.clock.install();
    await page.goto('#/jobs/user/u2');
    await expect(page.getByRole('alert')).toContainText('Read access denied for jobs.');
    await page.clock.runFor(60000);
    expect(calls).toBe(1);
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
    girder.consoleErrors.length = 0;
});

test('all jobs: admins see who launched; #/jobs works; a deleted dataset is said in words', async ({ page, girder }) => {
    const gone = 'a'.repeat(24);
    const job = { _id: 'j1', title: 'MRIQC', type: 'diadema_mriqc', status: 3, created: '2026-12-27T10:00:00Z',
        updated: '2026-12-27T10:00:00Z', meta: { session: `#folder/${gone}` } };
    const admin = { _id: 'u1', login: 'ada', admin: true };
    job.userId = 'u2';
    Object.assign(girder.routes, {
        'user/me': admin,
        user: [admin, { _id: 'u2', login: 'grace' }],
        'job/all': [job],
        job: [], // `#/jobs`: i propri
        [`folder/${gone}`]: () => ({ status: 400, json: { message: 'Invalid folder id.' } }),
        [`folder/${gone}/rootpath`]: () => ({ status: 400, json: { message: 'Invalid folder id.' } }),
    });
    await page.goto('#/admin/jobs');
    const row = page.getByRole('row', { name: /MRIQC/ });
    await expect(row.getByRole('link', { name: 'grace' })).toBeVisible();
    await expect(row).toContainText('Deleted dataset or session');
    await page.goto('#/jobs');
    await expect(page.getByRole('heading', { name: 'Your jobs' })).toBeVisible();
    girder.consoleErrors.length = 0;
});
