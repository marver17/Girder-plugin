/** Tappa 1c: upload di un dataset sintetico, con pausa, sessione scaduta, ripresa e pubblicazione. */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';

import { TOKEN, USER, expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/s1c-${name}.png`, animations: 'disabled' });

let root;
test.beforeAll(() => {
    root = join(mkdtempSync(join(tmpdir(), 'ng-e2e-')), 'ds-synthetic');
    mkdirSync(join(root, 'sub-01', 'anat'), { recursive: true });
    writeFileSync(join(root, 'dataset_description.json'), '{"Name":"Synthetic","BIDSVersion":"1.9.0"}');
    writeFileSync(join(root, 'sub-01', 'anat', 'sub-01_T1w.json'), '{}');
    writeFileSync(join(root, 'sub-01', 'anat', 'sub-01_T1w.nii.gz'), 'synthetic');
});
test.afterAll(() => rmSync(join(root, '..'), { recursive: true, force: true }));

function serve(girder, state) {
    let folders = 0;
    let uploads = 0;
    Object.assign(girder.routes, {
        collection: [{ _id: 'c1', name: 'Synthetic study', _accessLevel: 2 }, { _id: 'c2', name: 'Read only',
            _accessLevel: 0 }],
        folder: (request) => (request.method() === 'POST' ? { json: { _id: `f${folders++}` } } : { json: [] }),
        item: [],
        'bids_import/staging': { _id: 'st' },
        file: () => {
            // il secondo file trova la sessione scaduta, una volta sola
            if (uploads++ === 1 && state.expire) {
                state.expire = false;
                return { status: 401, json: { message: 'You must be logged in.' } };
            }
            return { json: { _id: `up${uploads}` } };
        },
        'file/chunk': { _id: 'file' },
        'bids_import/staging/st/check': { warnings: [{ code: 'UNEXPECTED_FILE', path: 'sub-01/x.txt' }] },
        'bids_hive/tools': {},
        'bids_import/staging/st/promote': { folder: { _id: 'd9' } },
        'folder/d9': { _id: 'd9', name: 'ds-synthetic', _accessLevel: 2 },
        'bids_import/dataset/d9': { present: false },
        'user/authentication': { authToken: { token: TOKEN }, user: USER },
    });
}

async function choose(page) {
    await page.getByRole('button', { name: 'Upload BIDS dataset' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('option', { name: /Read only/ })).toHaveCount(0);
    await dialog.getByLabel('Destination').selectOption('collection:c1');
    await dialog.getByLabel('Dataset folder').setInputFiles(root);
    await expect(dialog).toContainText('1 subject, 0 sessions, 3 files');
    await shot(page, 'choose');
    await dialog.getByRole('button', { name: 'Upload', exact: true }).click();
}

test.beforeEach(async ({ page }) => signedIn(page));

test('upload, session expiry, sign in again, resume, publish', async ({ page, girder }) => {
    serve(girder, { expire: true });
    const logged = [];
    page.on('console', (m) => logged.push(m.text()));
    await page.goto('');
    await choose(page);
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await page.getByLabel('Login or email').fill('ada');
    await page.getByLabel('Password').fill('synthetic');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    const panel = page.getByRole('region', { name: 'Upload' });
    await expect(panel).toContainText('Your session expired');
    await expect(panel).toContainText('1 of 3 files');
    await shot(page, 'paused');
    await panel.getByRole('button', { name: 'Resume' }).click();
    await expect(panel).toContainText('Ready to finish');
    await expect(panel).toContainText('3 of 3 files');
    await expect(panel).toContainText('File outside a data type folder');
    await expect(panel).toContainText('Visibility follows the destination');
    await panel.getByText('Files', { exact: true }).click();
    await expect(panel.getByText('uploaded')).toHaveCount(3);
    await shot(page, 'ready');
    await panel.getByRole('button', { name: 'Finish upload' }).click();
    await expect(page).toHaveURL(/#\/folder\/d9/);
    await expect(panel).toHaveCount(0);
    expect(logged.join('\n')).not.toMatch(/sub-01/);
});

test('resume rule next to the checkbox; pause', async ({ page, girder }) => {
    serve(girder, {});
    girder.routes.folder = (request) => {
        if (request.method() === 'POST') return { json: { _id: 'f' } };
        const q = new URL(request.url()).searchParams;
        if (q.get('name') === 'BIDS staging') return { json: [{ _id: 'root' }] };
        return { json: q.get('parentId') === 'root' ? [{ _id: 'st', bidsImport: { name: 'ds-synthetic',
            destinationId: 'c1', created: '2026-12-20T10:00:00Z' } }] : [] };
    };
    let release;
    const held = new Promise((resolve) => { release = resolve; });
    await page.route('**/api/v1/file/chunk*', async (route) => {
        await held;
        await route.fulfill({ json: {} });
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('');
    await page.getByRole('button', { name: 'Upload BIDS dataset' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Destination').selectOption('collection:c1');
    await dialog.getByLabel('Dataset folder').setInputFiles(root);
    await expect(dialog.getByRole('checkbox', { name: /Continue the unfinished upload/ })).toBeChecked();
    await expect(dialog).toContainText('same path, same size');
    await shot(page, 'resume-390');
    await dialog.getByRole('button', { name: 'Upload', exact: true }).click();
    const panel = page.getByRole('region', { name: 'Upload' });
    await panel.getByRole('button', { name: 'Pause' }).click();
    release();
    await expect(panel).toContainText('Paused');
    await expect(panel.getByRole('button', { name: 'Resume' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    await shot(page, 'paused-390');
    await panel.getByRole('button', { name: 'Close' }).click();
    await expect(panel).toHaveCount(0);
});

test('files left in staging are listed before publishing and can be removed', async ({ page, girder }) => {
    serve(girder, {});
    let removed = false;
    girder.routes.folder = (request) => {
        if (request.method() === 'POST') return { json: { _id: 'f' } };
        const q = new URL(request.url()).searchParams;
        if (q.get('name') === 'BIDS staging') return { json: [{ _id: 'root' }] };
        return { json: q.get('parentId') === 'root' ? [{ _id: 'st', bidsImport: { name: 'ds-synthetic',
            destinationId: 'c1', created: '2026-12-20T10:00:00Z' } }] : [] };
    };
    girder.routes.item = (request) => ({ json: !removed
        && new URL(request.url()).searchParams.get('folderId') === 'st'
        ? [{ _id: 'gone', name: 'old_notes.txt', size: 3 }] : [] });
    girder.routes['item/gone'] = (request) => {
        removed = request.method() === 'DELETE';
        return { json: {} };
    };
    await page.goto('');
    await choose(page);
    const panel = page.getByRole('region', { name: 'Upload' });
    await expect(panel).toContainText('1 file not found in the folder you selected');
    await expect(panel).toContainText('old_notes.txt');
    await shot(page, 'stale');
    await panel.getByRole('button', { name: 'Remove them from the upload' }).click();
    // niente DELETE senza conferma
    await expect(panel).toContainText('Delete 1 file from the upload?');
    expect(removed).toBe(false);
    await panel.getByRole('button', { name: 'Delete 1 file', exact: true }).click();
    await expect(panel).not.toContainText('old_notes.txt');
    await expect(panel.getByRole('button', { name: 'Finish upload' })).toBeEnabled();
    expect(removed).toBe(true);
});
