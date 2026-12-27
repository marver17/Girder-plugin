/** #95 e parti di amministrazione che sostituiscono la UI classica. Dati inventati. */
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/t7-${name}.png`, fullPage: true, animations: 'disabled' });
const ADMIN = { _id: 'u1', login: 'ada', admin: true, groups: [], groupInvites: [] };
const form = (request) => Object.fromEntries(new URLSearchParams(request.postData() ?? ''));
const F1 = 'a'.repeat(24);

test.beforeEach(async ({ page, girder }) => {
    girder.routes['user/me'] = ADMIN;
    await signedIn(page);
});

test('visual QC: the sets, a link to the review, creation after a preview', async ({ page, girder }) => {
    const posts = [];
    const set = { id: 's1', name: 'Synthetic review', status: 'open', creatorId: 'u1', key: 'ab' };
    Object.assign(girder.routes, {
        'bids_hive/qc': (request) => {
            if (request.method() === 'GET') return { json: [set] };
            posts.push(form(request));
            return { json: posts.at(-1).dryRun === 'true' ? { cases: [{}, {}], missing: [] } : { cases: 2 } };
        },
        'bids_hive/qc/s1': { ...set, hidden: 0 },
        'bids_hive/qc/s1/cases': [{ id: 'c1', order: 0 }, { id: 'c2', order: 1 }],
        'bids_hive/cohort/datasets': { datasets: [{ id: 'd1', name: 'Alpha' }] },
        'bids_hive/batch': [],
    });
    await page.goto('#/bids_hive/qc');
    await expect(page.getByRole('link', { name: 'Start review of Synthetic review' }))
        .toHaveAttribute('href', '#/nifti/review?set=s1&case=c1');
    await page.getByRole('button', { name: 'New review set' }).click();
    await page.getByLabel('Dataset').selectOption('d1');
    await page.getByLabel('Base image suffix').fill('T1w');
    await page.getByLabel('Overlay 1 suffix').fill('T2w');
    await page.getByLabel('Name', { exact: true }).fill('second');
    await expect(page.getByRole('button', { name: 'Create set' })).toBeDisabled();
    await page.getByRole('button', { name: 'Preview' }).click();
    await expect(page.getByText('cases ready')).toBeVisible();
    await shot(page, 'qc');
    await page.getByRole('button', { name: 'Create set' }).click();
    await expect(page.getByText('QC review set created with 2 cases.')).toBeVisible();
    expect(posts.map((p) => p.dryRun)).toEqual(['true', 'false']);
    expect(posts[1]).toMatchObject({ rootId: 'd1', name: 'second' });
});

test('jobs: system jobs hidden, dataset and session columns, filters, mask', async ({ page, girder }) => {
    const job = (id, type, title, status, meta) => ({ _id: id, type, title, status, meta, userId: 'u1' });
    Object.assign(girder.routes, {
        job: [job('j1', 'diadema_mriqc', 'DIADEMA MRI QC – sub-01 / ses-1', 3, { session: `#folder/${F1}` }),
            job('j2', 'celery', 'girder.tasks.deleteFolderTask', 3),
            job('j3', 'diadema_freesurfer', 'DIADEMA FreeSurfer – sub-02', 4)],
        [`folder/${F1}`]: { _id: F1, name: 'ses-1' },
        [`folder/${F1}/rootpath`]: [{ type: 'folder', object: { _id: 'd1', name: 'Synthetic BIDS' } },
            { type: 'folder', object: { _id: 'p', name: 'sub-01' } }],
    });
    await page.goto('#/jobs/user/u1');
    await expect(page.getByRole('status')).toContainText('2 of 2 jobs, 1 system jobs hidden');
    await expect(page.getByRole('cell', { name: 'Synthetic BIDS' })).toBeVisible();
    await expect(page.getByRole('cell', { name: 'sub-01 / ses-1', exact: true })).toBeVisible();
    await shot(page, 'jobs');
    await page.getByRole('combobox', { name: 'Status' }).selectOption('error');
    await expect(page.getByRole('status')).toContainText('1 of 2 jobs');
    await page.getByRole('combobox', { name: 'Status' }).selectOption('');
    await page.getByRole('combobox', { name: 'Dataset' }).selectOption('d1');
    await expect(page).toHaveURL(/dataset=d1/);
    await expect(page.getByRole('link', { name: 'DIADEMA MRI QC – sub-01 / ses-1' })).toBeVisible();
    await page.getByLabel('Mask subject and session').check();
    await expect(page.locator('main table')).not.toContainText('sub-0');
    await page.getByLabel('Show system jobs').check();
    await expect(page).toHaveURL(/system=1/); // il filtro dopo riparte dalla query aggiornata
    await page.getByRole('combobox', { name: 'Dataset' }).selectOption('');
    await expect(page.getByRole('link', { name: 'girder.tasks.deleteFolderTask' })).toBeVisible();
});

test('folders: create, rename, delete with the count and the wait for Girder', async ({ page, girder }) => {
    const calls = [];
    let gone = false;
    let asked = 0;
    const doc = (id, name) => ({ _id: id, name, _accessLevel: 2, parentCollection: 'collection', parentId: 'c1' });
    Object.assign(girder.routes, {
        'collection/c1': { _id: 'c1', name: 'Synthetic study', _accessLevel: 2, size: 0 },
        folder: (request) => {
            if (request.method() === 'POST') {
                calls.push(['POST', form(request)]);
                return { json: doc('f2', 'new') };
            }
            const parent = new URL(request.url()).searchParams.get('parentId');
            return { json: parent === 'c1' && !gone ? [doc('f1', 'raw data')] : [] };
        },
        'folder/f1/details': { nItems: 7, nFolders: 0 },
        'folder/f1': (request) => {
            if (request.method() !== 'GET') {
                calls.push([request.method(), form(request)]);
                return { json: request.method() === 'PUT' ? doc('f1', 'renamed') : { message: 'Marked' } };
            }
            gone = ++asked > 1;
            return gone ? { status: 400, json: { message: 'Invalid folder id (f1).' } } : { json: doc('f1', 'raw') };
        },
    });
    await page.goto('#/collection/c1');
    await page.getByRole('button', { name: 'New folder' }).click();
    await page.getByLabel('Folder name').fill('derived stuff');
    await page.getByRole('button', { name: 'Create folder' }).click();
    await expect.poll(() => calls.at(-1)?.[1])
        .toEqual({ parentType: 'collection', parentId: 'c1', name: 'derived stuff' });
    await page.getByRole('button', { name: 'Rename raw data' }).click();
    await page.getByLabel('New name of raw data').fill('renamed');
    await page.getByRole('button', { name: 'Rename', exact: true }).click();
    await expect.poll(() => calls.at(-1)).toEqual(['PUT', { name: 'renamed' }]);
    await page.getByRole('button', { name: 'Delete raw data' }).click();
    const dialog = page.getByRole('dialog', { name: 'Delete folder' });
    await expect(dialog).toContainText('The folder, 0 folders inside it and 7 items will be deleted.');
    await shot(page, 'delete');
    await dialog.getByRole('button', { name: 'Delete folder' }).click();
    await expect(dialog).toContainText('Deleting…');
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText('Empty collection.')).toBeVisible();
    expect(calls.map((c) => c[0])).toEqual(['POST', 'PUT', 'DELETE']);
});

test('a refused collection shows the server message', async ({ page, girder }) => {
    girder.routes['user/me'] = { ...ADMIN, admin: false };
    girder.routes.collection = (request) => (request.method() === 'POST'
        ? { status: 403, json: { message: 'You are not authorized to create collections.' } } : { json: [] });
    await page.goto('#/collections');
    await page.getByRole('button', { name: 'New collection' }).click();
    await page.getByLabel('Name', { exact: true }).fill('mine');
    await page.getByRole('button', { name: 'Create collection' }).click();
    await expect(page.getByRole('alert')).toContainText('You are not authorized to create collections.');
});

test('two-factor: set up with the key and a code in a header, then turn off', async ({ page, girder }) => {
    let enabled = false;
    const sent = [];
    Object.assign(girder.routes, {
        'user/u1': () => ({ json: { ...ADMIN, otp: enabled } }),
        'user/u1/otp': (request) => {
            sent.push([request.method(), request.headers()['girder-otp'] ?? '']);
            if (request.method() === 'POST') {
                return { json: { totpUri: 'otpauth://totp/x:ada?secret=FAKEOTPKEY&issuer=x' } };
            }
            enabled = request.method() === 'PUT';
            return { json: {} };
        },
    });
    await page.goto('#/useraccount/u1/otp');
    await page.getByRole('button', { name: 'Set up' }).click();
    await expect(page.getByLabel('Key')).toHaveValue('FAKEOTPKEY');
    await page.getByLabel('Code shown by the app').fill('123 456');
    await page.getByRole('button', { name: 'Turn on' }).click();
    await expect(page.getByText('Two-factor sign-in is on.')).toBeVisible();
    await page.getByRole('button', { name: 'Turn off…' }).click();
    await page.getByRole('button', { name: 'Turn off', exact: true }).click();
    await expect(page.getByText('Two-factor sign-in is off.')).toBeVisible();
    expect(sent).toEqual([['POST', ''], ['PUT', '123456'], ['DELETE', '']]);
});

test('admin: edit an S3 assetstore without showing the secret; collection policy; API link', async ({ page, girder }) => {
    const puts = [];
    const store = { _id: 'a1', name: 'main', type: 2, current: true, bucket: 'synthetic-bucket', prefix: '',
        accessKeyId: 'AKIAFAKE', secret: 'FAKESECRET-s3', service: '', region: 'r1' };
    Object.assign(girder.routes, {
        assetstore: [store],
        'assetstore/a1': (request) => {
            if (request.method() === 'PUT') puts.push(form(request));
            return { json: store };
        },
        'system/setting': (request) => {
            if (request.method() === 'PUT') {
                puts.push(JSON.parse(form(request).list));
                return { json: true };
            }
            return { json: {} };
        },
        'system/collection_creation_policy/access': { users: [], groups: [] },
        group: [{ _id: 'g1', name: 'Synthetic lab' }],
    });
    await page.goto('#/admin/assetstores');
    await page.getByRole('button', { name: 'Edit main' }).click();
    await page.getByLabel('Prefix').fill('study');
    await page.getByRole('button', { name: 'Save changes…' }).click();
    expect(puts).toHaveLength(0);
    await page.getByRole('button', { name: 'Save changes', exact: true }).click();
    await expect(page.getByText('Saved.')).toBeVisible();
    expect(puts[0]).toMatchObject({ prefix: 'study', secret: 'FAKESECRET-s3', current: 'true', region: 'r1' });
    expect(await page.content()).not.toContain('FAKESECRET');
    await shot(page, 'assetstores');
    await expect(page.getByRole('link', { name: 'REST API' })).toHaveAttribute('href', '/api/v1');

    await page.goto('#/admin/settings');
    const policy = page.getByRole('region', { name: 'Who can create collections' });
    await policy.getByLabel('Group').selectOption('g1');
    await policy.getByRole('button', { name: 'Save policy' }).click();
    await expect(policy.getByText('Saved.')).toBeVisible();
    expect(puts.at(-1)).toEqual([{ key: 'core.collection_create_policy',
        value: { open: false, users: [], groups: ['g1'] } }]);
});

test('filesystem assetstore: edit and make current send the octal permissions', async ({ page, girder }) => {
    const puts = [];
    const store = (id, name, current) => ({ _id: id, name, type: 0, current, root: `/data/${name}`, perms: 384 });
    Object.assign(girder.routes, {
        assetstore: [store('a1', 'main', true), store('a2', 'spare', false)],
        'assetstore/a1': (request) => (puts.push(form(request)), { json: {} }),
        'assetstore/a2': (request) => (puts.push(form(request)), { json: {} }),
    });
    await page.goto('#/admin/assetstores');
    await page.getByRole('button', { name: 'Edit main' }).click();
    await page.getByRole('button', { name: 'Save changes…' }).click();
    await page.getByRole('button', { name: 'Save changes', exact: true }).click();
    await expect(page.getByText('Saved.')).toBeVisible();
    await page.getByRole('button', { name: 'Make spare current' }).click();
    await page.getByRole('button', { name: 'Make current', exact: true }).click();
    await expect(page.getByText('New uploads now go to spare.')).toBeVisible();
    expect(puts).toEqual([
        { name: 'main', current: 'true', root: '/data/main', perms: '600' },
        { name: 'spare', current: 'true', root: '/data/spare', perms: '600' },
    ]);
});

test('access level 0 and 1 hide the buttons; a refused delete shows the server message', async ({ page, girder }) => {
    const doc = (id, name, level) => ({ _id: id, name, _accessLevel: level });
    let level = 0;
    Object.assign(girder.routes, {
        'collection/c1': () => ({ json: doc('c1', 'Synthetic study', level) }),
        folder: (request) => ({ json: new URL(request.url()).searchParams.get('parentId') === 'c1'
            ? [doc('f0', 'read only', 0), doc('f1', 'writable', 1), doc('f2', 'owned', 2)] : [] }),
        'folder/f2/details': { nItems: 0, nFolders: 0 },
        'folder/f2': () => ({ status: 403, json: { message: 'Admin access denied for folder.' } }),
    });
    await page.goto('#/collection/c1');
    await expect(page.getByRole('link', { name: 'owned', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'New folder' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Rename this collection' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: /^(Rename|Delete) read only/ })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Rename writable' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Delete writable' })).toHaveCount(0);
    await page.getByRole('button', { name: 'Delete owned' }).click();
    const dialog = page.getByRole('dialog', { name: 'Delete folder' });
    await expect(dialog).toContainText('Content you cannot see is deleted too.');
    await dialog.getByRole('button', { name: 'Delete folder' }).click();
    await expect(dialog.getByRole('alert')).toContainText('Admin access denied for folder.');

    level = 1;
    await page.reload();
    await expect(page.getByRole('button', { name: 'New folder' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Rename this collection' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Delete this collection' })).toHaveCount(0);
});

test('item: read the NIfTI header again', async ({ page, girder }) => {
    const calls = [];
    Object.assign(girder.routes, {
        'item/i1': { _id: 'i1', name: 'synthetic.nii.gz', folderId: 'f1', size: 10 },
        'item/i1/files': [],
        'item/i1/parseNifti': (request) => (calls.push(request.method()), { json: {} }),
        'folder/f1': { _id: 'f1', name: 'stuff', _accessLevel: 1, parentCollection: 'collection', parentId: 'c1' },
        'collection/c1': { _id: 'c1', name: 'Synthetic study' },
        folder: [],
        item: [],
    });
    await page.goto('#/item/i1');
    await page.getByRole('button', { name: 'Read NIfTI header again' }).click();
    await expect.poll(() => calls).toEqual(['POST']);
    await expect(page.getByText('Reading the NIfTI header…')).toHaveCount(0);
});
