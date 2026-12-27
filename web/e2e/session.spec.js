/** Tappa 1b: scheda della sessione, con dati inventati. */
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/s1b-${name}.png`, animations: 'disabled' });

const nifti = (dims, sidecar) => ({ meta: { dimensions: dims, pixelSpacing: [1, 1, 1.2, 2], time_units: 'sec',
    json_metadata: sidecar } });
const item = (id, name, extra = {}) => ({ _id: id, name, size: 2048, ...extra });
const T1 = 'sub-01_ses-1_T1w.nii.gz';

const FOLDERS = {
    u0: [{ _id: 'anat', name: 'anat' }, { _id: 'func', name: 'func' }, { _id: 'dwi', name: 'dwi' },
        { _id: 'fmap', name: 'fmap' }],
};
const ITEMS = {
    d1: [item('i-task', 'task-rest_bold.json'), item('i-desc', 'dataset_description.json')],
    s1: [],
    u0: [],
    anat: [item('i-t1', T1, { nifti: nifti([176, 256, 256], { EchoTime: 0.003, RepetitionTime: 2.3,
        MagneticFieldStrength: 3 }), diadema: { mriqc: { derivative_item_ids: ['r1', 'r2'] } } })],
    func: [item('i-bold', 'sub-01_ses-1_task-rest_bold.nii.gz', { nifti: nifti([64, 64, 36, 150]) }),
        item('i-ev', 'sub-01_ses-1_task-rest_events.tsv')],
    dwi: [item('i-dwi', 'sub-01_ses-1_dwi.nii.gz', { nifti: nifti([96, 96, 60, 4]) }),
        item('i-bval', 'sub-01_ses-1_dwi.bval'), item('i-bvec', 'sub-01_ses-1_dwi.bvec')],
    fmap: [item('i-fmap', 'sub-01_ses-1_dir-AP_epi.nii.gz', { nifti: nifti([64, 64, 36, 1], {}) }),
        item('i-fj', 'sub-01_ses-1_dir-AP_epi.json')],
};
const TEXT = {
    'i-task': JSON.stringify({ TaskName: 'rest', RepetitionTime: 2 }),
    'i-fj': JSON.stringify({ PhaseEncodingDirection: 'j-',
        IntendedFor: ['bids::sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz',
            'ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz'] }),
    'i-bval': '0 1000 1000\n',
    'i-bvec': '0 1 0 0\n0 0 1 0\n0 0 0 1\n',
    r1: '<html><head><script>parent.pwned = 1</script></head><body><a href="#end">Jump</a>'
        + '<h1>Synthetic MRIQC report</h1><div style="height:2000px"></div><h2 id="end">End</h2></body></html>',
    'i-log': 'synthetic log line\n',
};

function serve(girder) {
    const listItems = (request) => {
        const q = new URL(request.url()).searchParams;
        const all = ITEMS[q.get('folderId')] ?? [{ ...item('i-log', 'mriqc-j9.log') }];
        return { json: q.get('name') ? all.filter((i) => i.name === q.get('name')) : all };
    };
    const listFolders = (request) => {
        const q = new URL(request.url()).searchParams;
        const parent = q.get('parentId');
        const chain = { d1: ['sub-01', 'derivatives'], 'd1-sub-01': ['ses-1'], 'd1-sub-01-ses-1': ['func'],
            'd1-derivatives': ['mriqc'], 'd1-derivatives-mriqc': ['logs'] };
        if (parent === 'd1-sub-01-ses-1') return { json: [{ _id: 'func', name: 'func' }] };
        if (chain[parent] && !q.get('name')) {
            return { json: chain[parent].map((name) => ({ _id: `${parent}-${name}`, name })) };
        }
        if (q.get('name')) {
            const name = q.get('name');
            const id = name === 'func' ? 'func' : `${parent}-${name}`;
            return { json: chain[parent]?.includes(name) ? [{ _id: id, name }] : [] };
        }
        return { json: FOLDERS[parent] ?? [] };
    };
    Object.assign(girder.routes, {
        'bids_hive/dataset/d1/matrix': {
            dataset: { id: 'd1', name: 'Synthetic BIDS', subjects: 1, sessions: 1, datatypes: { anat: 1 },
                sizeBytes: 1e6 },
            tools: [{ id: 'mriqc', title: 'MRIQC' }],
            units: [{ id: 'u0', subject: 'sub-01', session: 'ses-1', datatypes: { anat: { T1w: 1 } },
                sizeBytes: 1e6, status: { mriqc: { status: 'completed', updated: '2026-12-22T10:00:00Z' } } }],
            mixedSubjects: [],
            totals: { mriqc: { completed: 1, failed: 0, running: 0, queued: 0, none: 0 } },
        },
        'folder/d1': { _id: 'd1', name: 'ds', public: false, _accessLevel: 0 },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        'folder/u0': { _id: 'u0', name: 'ses-1', parentId: 's1' },
        folder: listFolders,
        item: listItems,
        'folder/u0/rootpath': [{ type: 'folder', object: { _id: 'd1', name: 'ds' } },
            { type: 'folder', object: { _id: 's1', name: 'sub-01' } }],
        'bids_hive/folder/u0/jobs': [{ job_id: 'j9', tool: 'mriqc', job_status: 3, status: 'success', params: {},
            user: { id: 'u1' } }],
        'bids_hive/session/u0/results': { diadema: { mriqc: { status: 'completed',
            results: { derivative_item_ids: ['r1', 'r2'] } } } },
        'item/r1': item('r1', 'sub-01_ses-1_T1w.html'),
        'item/r2': item('r2', 'sub-01_ses-1_T1w+iqms.json'),
    });
    const all = [...Object.values(ITEMS).flat(), item('r1', 'sub-01_ses-1_T1w.html'), item('i-log', 'mriqc-j9.log')];
    for (const i of all) {
        girder.routes[`item/${i._id}/files`] = [{ _id: `f-${i._id}`, name: i.name, size: i.size }];
        girder.routes[`file/f-${i._id}/download`] = () => ({ contentType: 'text/plain', body: TEXT[i._id] ?? '' });
    }
    // come dopo la pubblicazione di bids_import: il sidecar sta nell'item dell'immagine
    girder.routes['item/i-t1/files'] = [{ _id: 'f-i-t1', name: T1, size: 2048 },
        { _id: 'f-t1json', name: 'sub-01_ses-1_T1w.json', size: 100 }];
}

test.beforeEach(async ({ page }) => signedIn(page));

for (const [size, viewport] of Object.entries({ desktop: { width: 1280, height: 900 }, 390: { width: 390, height: 844 } })) {
    test(`session panel at ${size}: files, parameters, problems, report, log`, async ({ page, girder }) => {
        await page.setViewportSize(viewport);
        serve(girder);
        await page.goto('#/folder/d1?unit=u0');
        const panel = page.getByRole('complementary', { name: 'Session details' });
        await expect(panel.getByRole('heading', { level: 3 })).toHaveText(
            ['anat', 'func', 'dwi', 'fmap', 'Processing (pipelines)']);
        const image = (name) => panel.locator('article', { has: page.locator('.ng-file', { hasText: name }) });
        await expect(image(T1)).toContainText('176 × 256 × 256');
        await expect(image(T1)).toContainText('1 × 1 × 1.2 mm');
        await expect(image(T1)).toContainText('0.003 s');
        await expect(image(T1)).toContainText('sub-01_ses-1_T1w.json');
        await expect(image(T1)).not.toContainText('Sidecar missing');
        await image(T1).getByText('Image metadata').click();
        await expect(image(T1).locator('.ng-meta')).toContainText('NIfTI header');
        await expect(image(T1).locator('.ng-meta')).toContainText('EchoTime');
        await image(T1).getByText('Image metadata').click();
        await expect(image('task-rest_bold')).toContainText('150 volumes');
        await expect(image('task-rest_bold')).toContainText('300 s');
        await expect(image('task-rest_bold')).toContainText('present');
        await expect(image('task-rest_bold')).toContainText('(inherited json)');
        await expect(image('task-rest_bold')).not.toContainText('Sidecar missing');
        await expect(image('_dwi.nii')).toContainText('.bval has 3 values, the image has 4 volumes.');
        await expect(image('_dwi.nii')).toContainText('Sidecar missing');
        await expect(image('dir-AP')).toContainText('missing file: sub-01/ses-1/func/sub-01_ses-1_task-nback_bold');
        await expect(image('dir-AP').locator('.ng-problems li')).toHaveCount(1);
        await expect(panel.getByRole('link', { name: `Open ${T1} in viewer` })).toHaveAttribute(
            'href', '#/nifti/compare?items=i-t1');
        const download = panel.getByRole('link', { name: `Download ${T1}` });
        await expect(download).toHaveAttribute('href', '/api/v1/file/f-i-t1/download');
        await shot(page, `panel-${size}`);

        const tool = panel.getByRole('article', { name: 'MRIQC' });
        if (viewport.width >= 1000) {
            // il pannello non copre le colonne: la tabella finisce dove comincia il pannello
            const table = await page.locator('.ng-units').boundingBox();
            expect(table.x + table.width).toBeLessThanOrEqual((await panel.boundingBox()).x);
        }
        await tool.getByRole('button', { name: 'Show log' }).click();
        await expect(tool.locator('pre')).toHaveText('synthetic log line\n');
        await tool.getByRole('button', { name: 'Show output files (2)' }).click();
        await expect(tool).toContainText('+iqms.json');
        await shot(page, `results-${size}`);

        await tool.getByRole('button', { name: 'Open report sub-01_ses-1_T1w.html' }).click();
        const frame = page.frameLocator('iframe[title="MRIQC report"]');
        await expect(frame.getByRole('heading', { name: 'Synthetic MRIQC report' })).toBeVisible();
        await frame.getByRole('link', { name: 'Jump' }).click();
        await expect(frame.getByRole('heading', { name: 'End' })).toBeInViewport();
        expect(await page.evaluate(() => window.pwned)).toBeUndefined();
        await shot(page, `report-${size}`);
        // col fuoco nel riquadro Esc va al report: c'e' il pulsante; riaperto, Esc chiude solo il dialogo
        await page.getByRole('button', { name: 'Close report' }).click();
        await tool.getByRole('button', { name: 'Open report sub-01_ses-1_T1w.html' }).click();
        await page.keyboard.press('Escape');
        await expect(page.locator('dialog.ng-report')).not.toBeVisible();
        await expect(panel).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    });
}

test('failed and cancelled runs: log line without colours, version, path, partial files', async ({ page, girder }) => {
    serve(girder);
    const matrix = girder.routes['bids_hive/dataset/d1/matrix'];
    matrix.tools = [{ id: 'mriqc', title: 'MRIQC' }, { id: 'lstai', title: 'LST-AI' }];
    matrix.units[0].status = { mriqc: { status: 'error', message: 'Error while running the job.' },
        lstai: { status: 'cancelled' } };
    matrix.totals.lstai = { completed: 0, failed: 0, running: 0, queued: 0, none: 1 };
    Object.assign(girder.routes, {
        'bids_hive/folder/u0/jobs': [
            { job_id: 'j9', tool: 'mriqc', job_status: 4, status: 'error', params: {}, user: { id: 'u1' },
                tool_version: 'MRIQC v25.1.0' },
            { job_id: 'j8', tool: 'lstai', job_status: 5, status: 'cancelled', params: {}, user: { id: 'u1' } }],
        'job/j9': { log: ['MRIQC running\n\u001b[31mValueError: synthetic bad header\u001b[0m\n',
            'Error: RuntimeError: mriqc failed (exit 1)\n'] },
        'bids_hive/session/u0/results': { diadema: { lstai: { status: 'cancelled',
            results: { derivative_item_ids: ['r2'] } } } },
        'item/r2': { ...item('r2', 'mask.nii.gz'), folderId: 'dsub' },
        'folder/dsub': { _id: 'dsub', name: 'sub-01', parentCollection: 'folder', parentId: 'dtool' },
        'folder/dtool': { _id: 'dtool', name: 'lstai', parentCollection: 'folder', parentId: 'dtop' },
        'folder/dtop': { _id: 'dtop', name: 'derivatives', parentCollection: 'folder', parentId: 'd1' },
    });
    await page.goto('#/folder/d1');
    const cell = page.locator('.ng-units .ng-state-failed');
    await cell.focus(); // anche da tastiera
    await expect(cell).toHaveAttribute('title', /^MRIQC failed: ValueError: synthetic bad header/);
    await page.getByRole('link', { name: 'sub-01' }).click();
    const panel = page.getByRole('complementary', { name: 'Session details' });
    const mriqc = panel.getByRole('article', { name: 'MRIQC' });
    await expect(mriqc.locator('.ng-errline')).toHaveText('MRIQC failed: ValueError: synthetic bad header');
    await expect(mriqc).toContainText('MRIQC 25.1.0');
    const lstai = panel.getByRole('article', { name: 'LST-AI' });
    await expect(lstai).toContainText('not validated results');
    await lstai.getByRole('button', { name: 'Show output files (1)' }).click();
    await expect(lstai).toContainText('derivatives/lstai/sub-01/mask.nii.gz');
    await mriqc.scrollIntoViewIfNeeded();
    await shot(page, 'failed-cancelled');
});
