/** Tappa 1: cartelle e collezioni (download, upload di file, permessi), con dati inventati. */
import { Buffer } from 'node:buffer';
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const FOLDER = { _id: 'f1', name: 'Synthetic folder', public: false, _accessLevel: 2 };
const ACCESS = { users: [{ id: 'u1', login: 'ada', name: 'Ada Synthetic', level: 2, flags: [] }], groups: [] };

test.beforeEach(async ({ page }) => signedIn(page));

test('folder: download links without token, upload in blocks, access dialog', async ({ page, girder }) => {
    const sent = [];
    const saved = [];
    let items = [];
    Object.assign(girder.routes, {
        'folder/f1': FOLDER,
        'bids_import/dataset/f1': { present: false },
        folder: [{ _id: 'f2', name: 'inner' }],
        item: () => ({ json: items }),
        file: (request) => { sent.push('file'); return { json: { _id: 'up1' } }; },
        'file/chunk': () => {
            sent.push('chunk');
            items = [{ _id: 'i1', name: 'notes.txt', size: 5 }];
            return { json: {} };
        },
        'folder/f1/access': (request) => {
            if (request.method() === 'PUT') {
                saved.push(new URLSearchParams(request.postData()));
                return saved.length === 1 ? { status: 403, json: { message: 'Admin access denied.' } } : { json: {} };
            }
            return { json: ACCESS };
        },
        group: [{ _id: 'g1', name: 'Synthetic lab' }],
    });
    await page.goto('#/folder/f1');
    await page.getByRole('button', { name: 'Download all' }).click();
    await expect(page.getByRole('link', { name: 'Download anyway' }))
        .toHaveAttribute('href', '/api/v1/folder/f1/download');
    await expect(page.getByRole('link', { name: 'Download inner' })).toHaveAttribute('href', '/api/v1/folder/f2/download');
    await page.getByLabel('Upload files').setInputFiles({ name: 'notes.txt', mimeType: 'text/plain',
        buffer: Buffer.from('hello') });
    await expect(page.getByText('1 of 1 files')).toBeVisible();
    await expect(page.getByRole('cell', { name: 'notes.txt', exact: true })).toBeVisible();
    expect(sent).toEqual(['file', 'chunk']);

    await page.getByRole('button', { name: 'Access' }).click();
    const dialog = page.getByRole('dialog', { name: 'Access to Synthetic folder' });
    await dialog.getByLabel('Add a user or a group').selectOption('group');
    await dialog.getByLabel('Name to search').fill('lab');
    await dialog.getByRole('button', { name: 'Search' }).click();
    await dialog.getByRole('button', { name: 'Add Synthetic lab' }).click();
    await dialog.getByLabel('Level of Synthetic lab').selectOption('1');
    await dialog.getByLabel(/Public: anyone/).check();
    await page.screenshot({ path: `${DIR}/t1-access.png` });
    await dialog.getByRole('button', { name: 'Save access' }).click();
    await expect(dialog.getByRole('alert')).toContainText('Admin access denied.');
    await dialog.getByRole('button', { name: 'Save access' }).click();
    await expect(dialog).toBeHidden();
    await expect(page.locator('.ng-badge')).toContainText('Public');
    expect(JSON.parse(saved[1].get('access')).groups).toEqual(
        [{ id: 'g1', name: 'Synthetic lab', level: 1, flags: [] }]);
    expect(saved[1].get('recurse')).toBe('false');
    await page.screenshot({ path: `${DIR}/t1-folder.png` });
    girder.consoleErrors.length = 0;
});

test('folder without write or admin rights: no upload, no access button', async ({ page, girder }) => {
    Object.assign(girder.routes, { 'folder/f1': { ...FOLDER, _accessLevel: 0 },
        'bids_import/dataset/f1': { present: false }, folder: [], item: [] });
    await page.goto('#/folder/f1');
    await expect(page.getByText('Empty folder.')).toBeVisible();
    await expect(page.getByLabel('Upload files')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Access' })).toHaveCount(0);
});

test('access: saved state is read again on reopen; making private covers the subfolders', async ({ page, girder }) => {
    let isPublic = true;
    const saved = [];
    Object.assign(girder.routes, {
        'folder/f1': () => ({ json: { ...FOLDER, public: isPublic } }),
        'bids_import/dataset/f1': { present: false },
        folder: [],
        item: [],
        'folder/f1/access': (request) => {
            if (request.method() !== 'PUT') return { json: ACCESS };
            const body = new URLSearchParams(request.postData());
            saved.push(body);
            isPublic = body.get('public') === 'true';
            return { json: {} };
        },
    });
    await page.goto('#/folder/f1');
    const dialog = page.getByRole('dialog', { name: 'Access to Synthetic folder' });
    const open = () => page.getByRole('button', { name: 'Access', exact: true }).click();
    const box = dialog.getByLabel(/Public: anyone/);
    const recurse = dialog.getByLabel(/Apply to all subfolders/);
    await open();
    await expect(box).toBeChecked();
    await box.uncheck();
    await expect(recurse).toBeChecked();
    await recurse.uncheck();
    await expect(dialog.getByRole('alert')).toContainText('Subfolders stay public');
    await recurse.check();
    await dialog.getByRole('button', { name: 'Save access' }).click();
    await expect(dialog).toBeHidden();
    expect([saved[0].get('public'), saved[0].get('recurse')]).toEqual(['false', 'true']);
    await open();
    await expect(box).not.toBeChecked();
    await expect(recurse).not.toBeChecked();
});

test('leaving during an upload asks first; unknown size asks before download', async ({ page, girder }) => {
    Object.assign(girder.routes, {
        'folder/f1': FOLDER,
        'bids_import/dataset/f1': { present: false },
        'folder/f2': { _id: 'f2', name: 'inner', _accessLevel: 0 },
        'bids_import/dataset/f2': { present: false },
        folder: (request) => ({ json: new URL(request.url()).searchParams.get('parentId') === 'f1'
            ? [{ _id: 'f2', name: 'inner' }] : [] }),
        item: [],
        file: { _id: 'up1' },
    });
    await page.route('**/api/v1/file/chunk*', () => {}); // il blocco non risponde: l'upload resta in corso
    await page.goto('#/folder/f1');
    await page.getByRole('button', { name: 'Download all' }).click();
    await expect(page.getByRole('alert')).toContainText('The size is not known.');
    await page.getByLabel('Upload files').setInputFiles({ name: 'notes.txt', mimeType: 'text/plain',
        buffer: Buffer.from('hello') });
    await page.getByRole('link', { name: 'inner', exact: true }).click();
    await expect(page.getByText('Leaving this page stops the upload.')).toBeVisible();
    await expect(page).toHaveURL(/folder\/f1$/);
    await page.getByRole('button', { name: 'Leave and stop' }).click();
    await expect(page).toHaveURL(/folder\/f2$/);
});
