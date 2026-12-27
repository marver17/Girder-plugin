/** Tappa 6: account e amministrazione. Dati inventati; i "segreti" sono stringhe finte da non trovare a video. */
import process from 'node:process';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/t6-${name}.png`, fullPage: true, animations: 'disabled' });
const ADA = { _id: 'u1', login: 'ada', firstName: 'Ada', lastName: 'Synthetic', email: 'ada@example.org',
    admin: true, status: 'enabled', groups: [], groupInvites: [] };
const BOB = { ...ADA, _id: 'u2', login: 'bob', firstName: 'Bob', admin: false };
const html = (page) => page.content();
const form = (request) => Object.fromEntries(new URLSearchParams(request.postData() ?? ''));

test.beforeEach(async ({ page, girder }) => {
    girder.routes['user/me'] = ADA;
    await signedIn(page);
});

test('account: profile, password in the body only, API key shown once', async ({ page, girder }) => {
    const sent = [];
    const urls = [];
    page.on('request', (r) => urls.push(r.url()));
    const record = (json = {}) => (request) => {
        sent.push([request.method(), form(request)]);
        return { json };
    };
    Object.assign(girder.routes, {
        'user/u1': (request) => (request.method() === 'PUT' ? record(ADA)(request) : { json: ADA }),
        'user/password': record(),
        'token/scopes': { custom: [{ id: 'core.data.read', name: 'Read data', description: 'Synthetic' }],
            adminCustom: [] },
        api_key: (request) => (request.method() === 'POST'
            ? record({ _id: 'k2', name: 'ci', key: 'FAKEKEY-new' })(request)
            : { json: [{ _id: 'k1', name: 'laptop', key: 'FAKEKEY-old', active: true, scope: null }] }),
    });
    await page.goto('#/useraccount/u1/info');
    await page.getByLabel('First name').fill('Adele');
    await page.getByRole('button', { name: 'Save profile' }).click();
    await expect(page.getByText('Profile saved.')).toBeVisible();

    await page.getByRole('tab', { name: 'Password' }).click();
    await page.getByLabel('Current password').fill('old-synthetic');
    await page.getByLabel('New password', { exact: true }).fill('new-synthetic');
    await page.getByLabel('New password again').fill('new-synthetic');
    await page.getByRole('button', { name: 'Change password' }).click();
    await expect(page.getByText('Password changed.')).toBeVisible();
    await expect(page.getByLabel('Current password')).toHaveValue('');
    expect(sent.at(-1)).toEqual(['PUT', { old: 'old-synthetic', new: 'new-synthetic' }]);

    await page.getByRole('tab', { name: 'API keys' }).click();
    await expect(page.getByRole('cell', { name: 'laptop', exact: true })).toBeVisible();
    expect(await html(page)).not.toContain('FAKEKEY-old');
    await page.getByLabel('Name', { exact: true }).fill('ci');
    await page.getByLabel('Limit what the key can do').check();
    await page.getByLabel(/Read data/).check();
    await page.getByRole('button', { name: 'Create key' }).click();
    await expect(page.getByLabel('New API key')).toHaveValue('FAKEKEY-new');
    expect(sent.at(-1)[1]).toEqual({ name: 'ci', scope: '["core.data.read"]' });
    await shot(page, 'keys');
    await page.getByRole('button', { name: 'I have copied it' }).click();
    await expect(page.getByLabel('New API key')).toHaveCount(0);
    expect(urls.join(' ')).not.toMatch(/synthetic|FAKEKEY/);
});

test('compute nodes: worker secrets never shown, kept on save, a new one shown once', async ({ page, girder }) => {
    const puts = [];
    const NEW = 'FAKESECRET-new-0000000000000000000000';
    const workers = [{ name: 'mriqc-1', mode: 'push', url: 'http://mriqc:8000', tools: ['mriqc'], enabled: false,
        hasSecret: true }];
    Object.assign(girder.routes, {
        'bids_hive/settings': (request) => {
            if (request.method() === 'GET') return { json: { 'diadema.workers': workers } };
            puts.push(JSON.parse(request.postData()));
            const saved = puts.at(-1)['diadema.workers'].map(({ regenerate, ...w }) => ({ ...w, hasSecret: true,
                ...(regenerate && { secret: NEW }) }));
            return { json: { updated: { 'diadema.workers': saved } } };
        },
        'bids_hive/workers/test': { ok: true, status: 'ok', tools: ['mriqc'],
            manifests: { mriqc: { version: '1', approved: null, current: false, digest: 'abc', command: ['mriqc'] } } },
        'bids_hive/workers/manifest/approve': { tool: 'mriqc', version: '1' },
    });
    await page.goto('#/plugins/bids_hive/config');
    const panel = page.getByRole('region', { name: 'Workers' });
    await expect(panel.getByLabel('URL')).toHaveValue('http://mriqc:8000');
    expect(await html(page)).not.toContain('FAKESECRET');
    await panel.getByRole('button', { name: 'Test mriqc-1' }).click();
    await panel.getByRole('button', { name: 'Approve mriqc' }).click();
    await expect(panel.getByText('mriqc approved.')).toBeVisible();
    await panel.getByRole('button', { name: 'Add worker' }).click();
    await panel.getByLabel('Name').nth(1).fill('remote');
    await panel.getByLabel('Mode').nth(1).selectOption('pull');
    await panel.getByLabel('Tools (comma separated)').nth(1).fill('mriqc');
    await page.getByRole('button', { name: 'Save configuration' }).click();
    await expect(page.getByLabel('Secret of remote')).toHaveValue(NEW);
    await expect(page.getByLabel('Secret of mriqc-1')).toHaveCount(0);
    expect(puts[0]['diadema.workers'].map((w) => [w.secret, w.regenerate])).toEqual(
        [[undefined, undefined], [undefined, true]]);
    // un secondo salvataggio non perde il secret non ancora copiato
    await page.getByRole('button', { name: 'Save configuration' }).click();
    await expect.poll(() => puts.length).toBe(2);
    await expect(page.getByLabel('Secret of remote')).toHaveValue(NEW);
    expect(puts[0]['diadema.launch_users']).toEqual([]);
    await shot(page, 'compute');
    await page.getByRole('button', { name: 'I have copied them' }).click();
    expect(await html(page)).not.toContain('FAKESECRET');
});

const POLICY = { 'system/collection_creation_policy/access': { users: [], groups: [] }, group: [] };

test('settings and sign-in providers: secrets are written, never read', async ({ page, girder }) => {
    Object.assign(girder.routes, POLICY);
    const asked = [];
    const puts = [];
    girder.routes['system/setting'] = (request) => {
        if (request.method() === 'PUT') {
            puts.push(JSON.parse(form(request).list));
            return { json: true };
        }
        const keys = JSON.parse(new URL(request.url()).searchParams.get('list'));
        asked.push(...keys);
        return { json: Object.fromEntries(keys.map((k) => [k, k === 'core.registration_policy' ? 'closed' : ''])) };
    };
    await page.goto('#/admin/settings');
    await page.getByRole('combobox', { name: /^Registration/ }).selectOption('open');
    await page.getByLabel('SMTP password', { exact: true }).fill('smtp-synthetic');
    await page.getByRole('button', { name: 'Save settings' }).click();
    await expect(page.getByText('Saved.', { exact: true })).toBeVisible();
    await expect(page.getByLabel('SMTP password', { exact: true })).toHaveValue('');
    expect(puts.flat().map((s) => s.key).sort()).toEqual(['core.registration_policy', 'core.smtp.password']);
    await shot(page, 'settings');

    await page.goto('#/plugins/oauth/config');
    await page.getByLabel('Client ID').fill('neurogirder');
    await page.getByLabel(/^Server URL/).fill('https://sso.example.org');
    await page.getByLabel('Realm').fill('lab');
    await page.getByRole('button', { name: 'Save Keycloak' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'Saved.' })).toBeVisible();
    expect(puts.at(-1).map((s) => s.key)).not.toContain('oauth.keycloak_client_secret');
    await page.getByLabel('Client secret').fill('oauth-synthetic');
    await page.getByRole('button', { name: 'Save Keycloak' }).click();
    await expect(page.getByLabel('Client secret')).toHaveValue('');
    expect(puts.at(-1).find((s) => s.key === 'oauth.keycloak_client_secret').value).toBe('"oauth-synthetic"');
    await page.getByLabel('Client ID').fill('');
    const before = puts.length;
    await page.getByRole('button', { name: 'Save Keycloak…' }).click();
    expect(puts).toHaveLength(before);
    await page.getByRole('button', { name: 'Remove and save' }).click();
    await expect.poll(() => puts.length).toBe(before + 1);
    expect(puts.at(-1).find((s) => s.key === 'oauth.keycloak_client_secret').value).toBe('""');
    expect(asked.filter((k) => /secret|password$/.test(k) && k !== 'core.enable_password_login')).toEqual([]);
});

test('users: create, disable, make admin with confirm; a 403 shows the server message', async ({ page, girder }) => {
    const calls = [];
    Object.assign(girder.routes, {
        user: (request) => {
            if (request.method() === 'POST') {
                calls.push(form(request));
                return { json: BOB };
            }
            return { json: [ADA, BOB] };
        },
        'user/u2': (request) => {
            calls.push([request.method(), form(request)]);
            return request.method() === 'DELETE'
                ? { status: 403, json: { message: 'Administrator access required.' } } : { json: BOB };
        },
    });
    await page.goto('#/users');
    await expect(page.getByRole('button', { name: 'Delete user ada' })).toHaveCount(0);
    await page.getByRole('button', { name: 'Disable bob' }).click();
    await expect(page.getByText('bob updated.')).toBeVisible();
    expect(calls.at(-1)[1]).toMatchObject({ status: 'disabled', firstName: 'Bob' });
    await page.getByRole('button', { name: 'Make admin bob' }).click();
    await page.getByRole('button', { name: 'Yes' }).click();
    await expect.poll(() => calls.at(-1)[1].admin).toBe('true');
    await shot(page, 'users');
    await page.getByRole('button', { name: 'Delete user bob' }).click();
    await page.getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('Administrator access required.');
});

test('groups, assetstores, all jobs', async ({ page, girder }) => {
    const calls = [];
    const record = (json) => (request) => {
        calls.push([request.method(), new URL(request.url()).search, form(request)]);
        return { json };
    };
    Object.assign(girder.routes, {
        user: [BOB],
        group: [{ _id: 'g1', name: 'Synthetic lab', description: 'Made up' }],
        'group/g1': { _id: 'g1', name: 'Synthetic lab', _accessLevel: 2, public: false },
        'group/g1/member': (request) => (request.method() === 'GET' ? { json: [BOB] } : record({})(request)),
        'group/g1/access': { _id: 'g1', access: { users: [{ id: 'u2', level: 1 }] },
            requests: [{ id: 'u3', login: 'eve', name: 'Eve' }] },
        'group/g1/invitation': (request) => (request.method() === 'GET' ? { json: [] } : record({})(request)),
        'group/g1/moderator': record({}),
        'group/g1/admin': record({}),
        assetstore: [{ _id: 'a1', name: 'main', type: 2, current: true, bucket: 'synthetic-bucket',
            secret: 'FAKESECRET-s3', capacity: { free: 1e9, total: 2e9 } }],
        'job/all': [{ _id: 'j1', title: 'Synthetic job', type: 'diadema_mriqc', status: 3, userId: 'u2' }],
    });
    await page.goto('#/groups');
    await page.getByRole('link', { name: 'Synthetic lab' }).click();
    await expect(page.getByLabel('Role of bob')).toHaveValue('1');
    await page.getByLabel('Role of bob').selectOption('2');
    await expect.poll(() => calls.at(-1)?.[2]).toEqual({ userId: 'u2' });
    await page.getByRole('button', { name: 'Remove bob' }).click();
    await page.getByRole('button', { name: 'Remove', exact: true }).click();
    await expect.poll(() => calls.at(-1).slice(0, 2)).toEqual(['DELETE', '?userId=u2']);
    await page.getByRole('tab', { name: 'Invitations' }).click();
    await page.getByRole('button', { name: 'Accept eve' }).click();
    await expect.poll(() => calls.at(-1)[2]).toMatchObject({ userId: 'u3', level: '0' });
    await shot(page, 'group');

    await page.goto('#/admin/assetstores');
    await expect(page.getByRole('cell', { name: 'synthetic-bucket' })).toBeVisible();
    expect(await html(page)).not.toContain('FAKESECRET');
    await page.goto('#/admin/jobs');
    await expect(page.getByRole('link', { name: 'Synthetic job' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'bob' })).toHaveAttribute('href', '#/user/u2');
    await page.setViewportSize({ width: 390, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('a password reset link leaves no token in the URL and asks only for the new password', async ({ page, girder }) => {
    const sent = [];
    Object.assign(girder.routes, {
        'user/password/temporary/u1': (request) => (new URL(request.url()).searchParams.get('token') === 'good'
            ? { json: { authToken: { token: 'token-finto' }, user: ADA } }
            : { status: 403, json: { message: 'The link has expired.' } }),
        'user/password': (request) => {
            sent.push(form(request));
            return { json: {} };
        },
    });
    await page.goto('#/useraccount/u1/token/good');
    await expect(page).toHaveURL(/useraccount\/u1\/password$/);
    await expect(page.getByLabel('Current password')).toHaveCount(0);
    await page.getByLabel('New password', { exact: true }).fill('new-synthetic');
    await page.getByLabel('New password again').fill('new-synthetic');
    await page.getByRole('button', { name: 'Change password' }).click();
    await expect(page.getByText('Password changed.')).toBeVisible();
    expect(sent[0]).toEqual({ old: 'good', new: 'new-synthetic' });

    await page.goto('#/useraccount/u1/token/expired');
    await expect(page.getByRole('alert')).toContainText('The link has expired.');
    await expect(page).toHaveURL(/token\/invalid$/);
});

test('settings: turning password sign-in off asks first; restoring one default keeps the other edits', async ({
    page, girder }) => {
    const puts = [];
    Object.assign(girder.routes, POLICY);
    girder.routes['system/setting'] = (request) => {
        if (request.method() !== 'GET') {
            puts.push(request.method());
            return { json: true };
        }
        const keys = JSON.parse(new URL(request.url()).searchParams.get('list'));
        return { json: Object.fromEntries(keys.map((k) => [k, k === 'core.enable_password_login' ? true : ''])) };
    };
    await page.goto('#/admin/settings');
    await page.getByRole('checkbox', { name: 'Allow sign-in with a password' }).uncheck();
    await page.getByLabel('SMTP host', { exact: true }).fill('mail.example.org');
    await page.getByRole('button', { name: 'Restore default of From address' }).click();
    await page.getByRole('button', { name: 'Restore', exact: true }).click();
    await expect(page.getByText('Default restored.')).toBeVisible();
    await expect(page.getByLabel('SMTP host', { exact: true })).toHaveValue('mail.example.org');
    await page.getByRole('button', { name: 'Save settings…' }).click();
    expect(puts).toEqual(['DELETE']);
    await page.getByRole('button', { name: 'Turn off and save' }).click();
    await expect(page.getByText('Saved.', { exact: true })).toBeVisible();
});
