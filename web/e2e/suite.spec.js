/** Una suite di 30 comandi fatta solo di manifest: catalogo, modulo, matrice e approvazione senza codice. */
import process from 'node:process';

import { SUITE } from '../test/suite.js';
import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';

test.beforeEach(async ({ page }) => signedIn(page));

test('30 commands: search, applicability, two multi-file roles, advanced parameters, columns', async ({
    page, girder,
}) => {
    const posts = [];
    const status = {};
    Object.assign(girder.routes, {
        'folder/d1': { _id: 'd1', name: 'ds', _accessLevel: 1, public: false },
        'bids_import/dataset/d1': { present: true, isDerivative: false, description: { Name: 'Synthetic BIDS' } },
        'bids_import/dataset/d1/validation': {},
        folder: [],
        item: [],
        'bids_hive/tools': SUITE,
        'bids_hive/dataset/d1/matrix': () => ({ json: {
            dataset: { id: 'd1', subjects: 1, sessions: 1, datatypes: { anat: 1 }, sizeBytes: 1 },
            tools: Object.values(SUITE).map((m) => ({ id: m.tool, title: m.title })),
            units: [{ id: 'u0', subject: 'sub-01', session: 'ses-1', datatypes: { anat: { T1w: 2 }, func: { bold: 1 } },
                sizeBytes: 1, status }],
            mixedSubjects: [],
            totals: Object.fromEntries(Object.keys(SUITE).map((id) => [id,
                { completed: status[id] ? 1 : 0, failed: 0, running: 0, queued: 0, none: status[id] ? 0 : 1 }])) } }),
        'folder/u0': { _id: 'u0', parentId: 's1' },
        'folder/u0/rootpath': [],
        'bids_hive/folder/u0/jobs': [],
        'bids_hive/session/u0/results': { diadema: {} },
        'bids_hive/session/u0/participant_label': { label: '01' },
        'bids_hive/session/u0/files': { files: [
            { file_id: 't1', name: 'sub-01_ses-1_run-1_T1w.nii.gz', modality: 'T1w' },
            { file_id: 't2', name: 'sub-01_ses-1_run-2_T1w.nii.gz', modality: 'T1w' },
            { file_id: 'b1', name: 'sub-01_ses-1_task-rest_bold.nii.gz', modality: 'bold' }] },
        'bids_hive/session/u0/run/afni-00': (request) => {
            const body = Object.fromEntries(new URLSearchParams(request.postData()));
            posts.push(body);
            const ambiguous = [{ role: 't1w', max: 3, files: ['sub-01_ses-1_run-2_T1w.nii.gz'] }];
            // alla conferma le immagini sono cambiate: 400 con la lista
            if (!body.dryRun) {
                return { status: 400, json: { message: 'Several images fit the same input.', type: 'rest',
                    extra: { code: 'ambiguous', ambiguous } } };
            }
            if (!body.t1wFileId && !body.selection) {
                return { json: { dryRun: true, code: 'ambiguous', ambiguous: [{ role: 't1w', max: 3,
                    files: ['sub-01_ses-1_run-1_T1w.nii.gz', 'sub-01_ses-1_run-2_T1w.nii.gz'] }] } };
            }
            return { json: { dryRun: true, folder: 'derivatives/afni-00', variant: null, effective: {},
                existing: null, legacy: null } };
        },
    });
    await page.goto('#/folder/d1?unit=u0');
    // nessun tool ha uno stato: nessuna colonna di tool
    await expect(page.getByRole('button', { name: 'Tool columns (0 of 30)' })).toBeVisible();
    const panel = page.getByRole('complementary', { name: 'Session details' });
    await panel.getByRole('button', { name: 'Run a tool' }).click();
    const catalog = page.getByRole('dialog', { name: 'Choose a tool' });
    const search = catalog.getByRole('searchbox');
    await expect(search).toBeFocused();
    await expect(catalog.getByRole('status')).toContainText('30 tools, 3 not applicable hidden');
    await catalog.getByLabel('Applicable to this session').uncheck();
    await search.fill('3dAlli');
    await expect(catalog.getByRole('row', { name: /3dAllineate/ })).toContainText('Needs FLAIR');
    await expect(catalog.getByRole('button', { name: '3dAllineate' })).toHaveAttribute('aria-disabled', 'true');
    await search.fill('');
    await page.screenshot({ path: `${DIR}/s-catalog.png` });
    await search.fill('skull');
    await search.press('Enter');
    await expect(catalog).toHaveCount(0);
    await expect(panel.getByRole('group', { name: '3dSkullStrip launch' })).toBeFocused();
    await expect(panel.getByRole('group', { name: /T1w images/ })).toBeVisible();
    // due T1w: nessuna spuntata, il server chiede di scegliere
    await expect(panel.getByRole('checkbox', { name: /run-1_T1w/ }).first()).not.toBeChecked();
    await expect(panel.getByRole('checkbox', { name: /task-rest_bold.*bold is not accepted/ }).first())
        .toBeDisabled();
    await panel.getByRole('button', { name: 'Review and run' }).click();
    const several = panel.getByRole('group', { name: 'Several images fit one input' });
    await expect(several).toContainText('run-2_T1w');
    await several.getByLabel('Then keep').selectOption('highest-run');
    await panel.getByRole('checkbox', { name: 'None: leave this input empty' }).check();
    await panel.getByText('Advanced parameters (25), 0 changed').click();
    await panel.getByLabel('Setting 7 -s7').fill('70');
    await expect(panel.getByText('Advanced parameters (25), 1 changed')).toBeVisible();
    await page.screenshot({ path: `${DIR}/s-form.png`, fullPage: true });
    await panel.getByRole('button', { name: 'Review and run' }).click();
    await expect(panel.getByRole('alertdialog')).toContainText('use the highest run number');
    // la regola resta visibile finche' e' attiva
    await expect(several.getByRole('button', { name: 'Clear rule' })).toBeVisible();
    expect(posts[1]).toMatchObject({ selection: 'highest-run', boldFileId: 'none', p7: '70', dryRun: 'true' });
    expect(posts[1].t1wFileId).toBeUndefined();
    await panel.getByRole('button', { name: 'Confirm run' }).click();
    await expect(panel.getByRole('alert')).toContainText('Several images fit the same input.');
    await expect(several).toBeVisible();
    girder.consoleErrors.length = 0;
    // recenti in cima, ricordati come soli id
    await panel.getByRole('button', { name: 'Run a tool' }).click();
    await expect(catalog.getByRole('row').nth(1)).toContainText('Recently used');
    expect(await page.evaluate(() => localStorage.getItem('neurogirder.recentTools'))).toBe('["afni-00"]');
    await catalog.getByRole('button', { name: 'Close' }).click();
    // scelta manuale delle colonne, ricordata
    await page.getByRole('button', { name: 'Tool columns (0 of 30)' }).click();
    await page.getByRole('checkbox', { name: 'AFNI 3dSkullStrip' }).check();
    await page.keyboard.press('Escape');
    await page.reload();
    await expect(page.getByRole('button', { name: 'Tool columns (1 of 30)' })).toBeVisible();
});

test('admin: offered tools assigned, manifests reviewed, all approved after one confirm', async ({ page, girder }) => {
    const approved = [];
    const offer = (tool) => ({ version: 2, approved: approved.includes(tool) ? 2 : null,
        current: approved.includes(tool), digest: `${tool}-digest`, command: ['3dSkullStrip', '-prefix', 'out'],
        inputs: SUITE['afni-00'].inputs, params: SUITE['afni-00'].params,
        results: { files: { outputs: [{ path: 'out.nii.gz', name: 'desc-brain_mask.nii.gz' }] } },
        resources: { cpu: 2, memory_gb: 4 } });
    Object.assign(girder.routes, {
        'bids_hive/settings': { 'diadema.workers': [{ name: 'afni-1', mode: 'push', url: 'http://afni:8000',
            tools: ['a', 'b', 'd'], enabled: false, hasSecret: true }] },
        'bids_hive/workers/test': () => ({ json: { ok: true, status: 'ok', tools: ['a', 'b', 'c'],
            manifests: { a: offer('a'), b: offer('b'),
                d: { ...offer('d'), current: true, refresh: !approved.includes('d') } },
            available: { c: offer('c') } } }),
        'bids_hive/workers/manifest/approve': (request) => {
            approved.push(new URLSearchParams(request.postData()).get('tool'));
            return { json: {} };
        },
    });
    await page.goto('#/plugins/bids_hive/config');
    const panel = page.getByRole('region', { name: 'Workers' });
    await panel.getByRole('button', { name: 'Test afni-1' }).click();
    await panel.getByText('Review manifest of a').click();
    const review = panel.locator('details[open]');
    await expect(review).toContainText('3dSkullStrip -prefix out');
    await expect(review).toContainText('t1w: T1w, 1 to 3 file(s), 1 chosen automatically, flag -anat');
    await expect(review).toContainText('p0 (-s0): integer, allowed 0 to 100, default 0');
    await expect(review).toContainText('out.nii.gz saved as desc-brain_mask.nii.gz');
    await page.screenshot({ path: `${DIR}/s-admin.png`, fullPage: true });
    await expect(panel.getByRole('button', { name: 'Update d' })).toBeVisible();
    await panel.getByRole('button', { name: 'Approve all new or changed…' }).click();
    await expect(panel.getByRole('alertdialog')).toContainText('a v2 (3dSkullStrip -prefix out); b v2');
    expect(approved).toEqual([]);
    await panel.getByRole('button', { name: 'Approve all', exact: true }).click();
    await expect(panel.getByText('3 manifests approved.')).toBeVisible();
    expect(approved).toEqual(['a', 'b', 'd']);
    await expect(panel.getByRole('button', { name: 'Update d' })).toHaveCount(0);
    await panel.getByRole('button', { name: 'Assign c' }).click();
    await expect(panel.getByLabel('Tools (comma separated)')).toHaveValue('a, b, d, c');
});
